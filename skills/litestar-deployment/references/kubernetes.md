# Kubernetes and GKE Deployment

- [Architecture](#architecture)
- [API Deployment](#api-deployment)
- [Worker Deployment](#worker-deployment)
- [GKE Autopilot Scale-Out and Ephemeral PVCs](#gke-autopilot-scale-out-and-ephemeral-pvcs)
- [Database Migration Job](#database-migration-job)
- [HorizontalPodAutoscaler](#horizontalpodautoscaler)
- [Ingress with TLS](#ingress-with-tls)
- [GKE Workload Identity](#gke-workload-identity)
- [Resource Sizing](#resource-sizing)

Production Kubernetes and GKE manifests for Litestar web APIs, workers, migrations, autoscaling, and Workload Identity.

## Architecture

```text
Ingress (nginx) -> api-service -> API Deployment (Litestar + Granian)
                                  Worker Deployment (SAQ / queues)
                                  PostgreSQL / Redis
```

## API Deployment

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: api
  namespace: {{ namespace }}
  labels:
    app: api
spec:
  replicas: {{ api_replicas }}
  selector:
    matchLabels:
      app: api
  strategy:
    type: RollingUpdate
    rollingUpdate:
      maxSurge: 1
      maxUnavailable: 0
  template:
    metadata:
      labels:
        app: api
    spec:
      serviceAccountName: {{ service_account_name }}
      securityContext:
        runAsNonRoot: true
        runAsUser: 65532
        runAsGroup: 65532
        fsGroup: 65532
        seccompProfile:
          type: RuntimeDefault
      containers:
        - name: api
          image: {{ api_image_repo }}:{{ image_tag }}
          ports:
            - name: http
              containerPort: 8000
          env:
            - name: SAQ_USE_SERVER_LIFESPAN
              value: "false"
          envFrom:
            - configMapRef:
                name: app-config
            - secretRef:
                name: app-secrets
          securityContext:
            allowPrivilegeEscalation: false
            readOnlyRootFilesystem: true
            capabilities:
              drop: ["ALL"]
          resources:
            requests:
              memory: "512Mi"
              cpu: "200m"
            limits:
              memory: "1Gi"
              cpu: "1000m"
          volumeMounts:
            - name: tmp-volume
              mountPath: /tmp
          startupProbe:
            httpGet:
              path: /health
              port: 8000
            initialDelaySeconds: 5
            periodSeconds: 5
            failureThreshold: 30
          livenessProbe:
            httpGet:
              path: /health
              port: 8000
            periodSeconds: 15
            failureThreshold: 3
          readinessProbe:
            httpGet:
              path: /health
              port: 8000
            periodSeconds: 5
            failureThreshold: 3
      terminationGracePeriodSeconds: 60
      volumes:
        - name: tmp-volume
          emptyDir: {}
```

## Worker Deployment

Use `Dockerfile.worker` (`litestar workers run` for `litestar-saq` or `litestar queues run --max-concurrency 10 --drain-timeout 30.0` for `litestar-queues`):

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: worker
  namespace: {{ namespace }}
spec:
  replicas: {{ worker_replicas }}
  selector:
    matchLabels:
      app: worker
  template:
    spec:
      serviceAccountName: {{ service_account_name }}
      securityContext:
        runAsNonRoot: true
        runAsUser: 65532
        runAsGroup: 65532
        fsGroup: 65532
        seccompProfile:
          type: RuntimeDefault
      containers:
        - name: worker
          image: {{ worker_image_repo }}:{{ image_tag }}
          env:
            - name: SAQ_USE_SERVER_LIFESPAN
              value: "false"
          envFrom:
            - configMapRef:
                name: app-config
            - secretRef:
                name: app-secrets
          securityContext:
            allowPrivilegeEscalation: false
            readOnlyRootFilesystem: true
            capabilities:
              drop: ["ALL"]
          resources:
            requests:
              memory: "512Mi"
              cpu: "200m"
            limits:
              memory: "1Gi"
              cpu: "1000m"
          volumeMounts:
            - name: tmp-volume
              mountPath: /tmp
      terminationGracePeriodSeconds: 120
      volumes:
        - name: tmp-volume
          emptyDir: {}
```

Set `terminationGracePeriodSeconds: 120` above `--workers-kill-timeout + 5`s and `--drain-timeout`. With `litestar-queues`, add a `CronJob` running `litestar queues run-maintenance` to reconcile external executions, recover stale tasks, and prune terminal history.

## GKE Autopilot Scale-Out and Ephemeral PVCs

Use `Scale-Out` nodes, generic ephemeral PVCs for isolated `/work/tmp` scratch storage, and an optional private worker health port (`8081/healthz`):

```yaml
spec:
  nodeSelector:
    cloud.google.com/compute-class: Scale-Out
  containers:
    - name: worker
      ports:
        - name: health
          containerPort: 8081
      livenessProbe:
        httpGet:
          path: /healthz
          port: health
        periodSeconds: 15
      volumeMounts:
        - name: work-tmp
          mountPath: /work/tmp
  volumes:
    - name: work-tmp
      ephemeral:
        volumeClaimTemplate:
          spec:
            accessModes: ["ReadWriteOnce"]
            storageClassName: premium-rwo
            resources:
              requests:
                storage: 20Gi
```

## Database Migration Job

Run migrations as a one-off `Job` before rolling out a new API image:

```yaml
apiVersion: batch/v1
kind: Job
metadata:
  name: db-migrate-{{ image_tag }}
  namespace: {{ namespace }}
spec:
  backoffLimit: 1
  template:
    spec:
      restartPolicy: Never
      serviceAccountName: {{ service_account_name }}
      securityContext:
        runAsNonRoot: true
        runAsUser: 65532
        runAsGroup: 65532
      containers:
        - name: migrate
          image: {{ api_image_repo }}:{{ image_tag }}
          # advanced-alchemy: ["litestar", "database", "upgrade", "--no-prompt"]
          # sqlspec:          ["litestar", "db", "upgrade", "--no-prompt"]
          command: ["litestar", "database", "upgrade", "--no-prompt"]
          envFrom:
            - configMapRef:
                name: app-config
            - secretRef:
                name: app-secrets
```

## HorizontalPodAutoscaler

```yaml
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: api-hpa
  namespace: {{ namespace }}
spec:
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: api
  minReplicas: 2
  maxReplicas: 10
  metrics:
    - type: Resource
      resource:
        name: cpu
        target:
          type: Utilization
          averageUtilization: 60
    - type: Resource
      resource:
        name: memory
        target:
          type: Utilization
          averageUtilization: 75
  behavior:
    scaleDown:
      stabilizationWindowSeconds: 300
      policies:
        - type: Percent
          value: 25
          periodSeconds: 60
    scaleUp:
      stabilizationWindowSeconds: 0
      policies:
        - type: Percent
          value: 100
          periodSeconds: 15
        - type: Pods
          value: 4
          periodSeconds: 15
      selectPolicy: Max
```

## Ingress with TLS

```yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: app-ingress
  annotations:
    cert-manager.io/cluster-issuer: letsencrypt-prod
    nginx.ingress.kubernetes.io/force-ssl-redirect: "true"
    nginx.ingress.kubernetes.io/proxy-body-size: "50m"
spec:
  ingressClassName: nginx
  tls:
    - hosts: [app.example.com]
      secretName: app-tls
  rules:
    - host: app.example.com
      http:
        paths:
          - path: /health
            pathType: Exact
            backend:
              service: { name: api-service, port: { number: 80 } }
          - path: /
            pathType: Prefix
            backend:
              service: { name: api-service, port: { number: 80 } }
```

## GKE Workload Identity

```yaml
apiVersion: v1
kind: ServiceAccount
metadata:
  name: litestar-app
  namespace: {{ namespace }}
  annotations:
    iam.gke.io/gcp-service-account: app-sa@my-project.iam.gserviceaccount.com
```

```bash
gcloud iam service-accounts add-iam-policy-binding \
    app-sa@my-project.iam.gserviceaccount.com \
    --role roles/iam.workloadIdentityUser \
    --member "serviceAccount:my-project.svc.id.goog[namespace/litestar-app]"
```

## Resource Sizing

| Resource | Dev | Prod |
| --- | --- | --- |
| API / Worker replicas | `1` / `1` | `2-10` (HPA) |
| API CPU request / limit | `100m` / `500m` | `200m` / `1000m` |
| API memory request / limit | `256Mi` / `512Mi` | `512Mi` / `1Gi` |
| DB storage | `5Gi` | `20Gi` |
| HPA CPU target | `70%` | `60%` |
