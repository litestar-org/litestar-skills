# Service, Storage, Broker, and Cloud Emulator Reference

Cache, search, NoSQL, storage, broker, email, and cloud-emulator modules (19 of the 39 modules) plus key service attributes and helpers. For relational, embedded, and core runtime exports, see [reference.md](reference.md).

All container providers also accept uniform tuning fixtures: `*_env`, `*_mem_limit`, `*_tmpfs`, `*_platform`, `*_port`, and `*_startup_timeout`.

## Non-Relational and Emulator Modules

| Integration | Module | Service class(es) | Service fixtures | Key config fixtures |
| --- | --- | --- | --- | --- |
| MongoDB | `docker.mongodb` | `MongoDBService` | `mongodb_service` | `mongodb_{image,username,password,database_name,port,replica_set}` |
| Redis / Dragonfly / KeyDB | `docker.redis` | `RedisService` | `redis_service`, `dragonfly_service`, `keydb_service` | `{redis,dragonfly,keydb}_{host,port,image}` |
| Valkey | `docker.valkey` | `ValkeyService` | `valkey_service` | `valkey_{host,port,image}` |
| Elasticsearch 7/8/9 | `docker.elastic_search` | `ElasticsearchService` | `elasticsearch_service`, `elasticsearch_{7,8,9}_service` | `elasticsearch_{7,8,9}_image`, `elasticsearch_service_memory_limit` (`"1g"`), `xdist_elasticsearch_isolation_level` (`"server"`) |
| BigQuery emulator | `docker.bigquery` | `BigQueryService` | `bigquery_service` | `bigquery_{image,platform}` (`DEFAULT_BIGQUERY_DATASET = "test_dataset"`) |
| Spanner emulator | `docker.spanner` | `SpannerService` | `spanner_service` | `spanner_{image,project,instance_name,database_name}` |
| Pub/Sub emulator | `docker.pubsub` | `PubSubService` | `pubsub_service` | `pubsub_{image,project}` |
| Azure Blob / Azurite | `docker.azure_blob` | `AzureBlobService` | `azure_blob_service` | `azure_blob_{image,port,startup_timeout,default_container_name}`, `azurite_in_memory`, `xdist_azure_blob_isolation_level` |
| MinIO | `docker.minio` | `MinioService` | `minio_service` | `minio_image` (`cgr.dev/chainguard/minio:latest`), `minio_{access_key,secret_key,secure,default_bucket_name}` |
| RustFS | `docker.rustfs` | `RustfsService` | `rustfs_service` | `rustfs_{image,access_key,secret_key,secure,default_bucket_name}` |
| SeaweedFS | `docker.seaweedfs` | `SeaweedFSService` | `seaweedfs_service` | `seaweedfs_image` (`chrislusf/seaweedfs:latest`), `seaweedfs_{access_key,secret_key,secure,default_bucket_name,port}`, `xdist_seaweedfs_isolation_level` |
| Garage | `docker.garage` | `GarageService` | `garage_service` | `garage_image` (`dxflrs/garage:v2.6.0`), `garage_{access_key,secret_key,region,admin_token,admin_port,default_bucket_name,port}`, `xdist_garage_isolation_level` |
| Redpanda (Kafka) | `docker.redpanda` | `RedpandaService` | `redpanda_service` | `redpanda_{image,port}` |
| RabbitMQ | `docker.rabbitmq` | `RabbitMQService` | `rabbitmq_service` | `rabbitmq_{image,username,password,vhost}` |
| LocalStack / MiniStack | `docker.localstack` | `LocalStackService` | `localstack_service` | `localstack_image` (`ministackorg/ministack:latest`), `localstack_{auth_token,region,access_key,secret_key,services,resource_prefix}` |
| Floci (AWS/GCP/Azure/OCI) | `docker.floci` | `FlociAWSService`, `FlociGCPService`, `FlociAzureService`, `FlociOCIService` | `floci_{aws,gcp,az,oci}_service` | `floci_resource_prefix`, `floci_{aws,gcp,az,oci}_{image,port}`, `floci_{aws,gcp,oci}_default_bucket_name`, `floci_az_default_container_name` |
| Cloudflare (Miniflare 5) | `docker.cloudflare` | `CloudflareService` | `cloudflare_service` | `cloudflare_{image,miniflare_version,kv_namespaces,r2_buckets,d1_databases,access_key_id,secret_access_key,startup_timeout}` |
| Mailpit | `docker.mailpit` | `MailpitService` | `mailpit_service`, `mailpit_inbox` | `mailpit_image` (`axllent/mailpit:latest`), `mailpit_{smtp,http}_port`, `xdist_mailpit_isolation_level` (`"server"`) |
| MailDotNull | `docker.maildotnull` | `MailDotNullService` | `maildotnull_service`, `maildotnull_inbox` | `maildotnull_image` (`maildotnull/maildotnull:0.1.18`), `maildotnull_{smtp,starttls,smtps,http}_port`, `xdist_maildotnull_isolation_level` (`"server"`) |

## Key Service Methods and Attributes

Every container service inherits `host`, `port`, `container`, `container_port`, `copy_to()`, `copy_from()`, `exec_command()`, and `internal_ip()` from `ServiceContainer`.

- **`PostgresService` / `PostgresReplicationService` / `EmbeddedPostgresService`**: `.dsn`, `.connection_config`, `.uri`, `.url()`, `exec_sql()`, `ensure_template()`, `create_worker_database_from_template()`, `sweep_worker_databases()`. Helpers: `provide_postgres_service`, `provide_postgres_logical_service`, `provide_postgres_replication_service`, `provide_external_postgres_service`.
- **`PgBouncerService`**: `pool_mode`, `upstream`, `.dsn`, `.connection_config`, `.uri`, `.url()`; helpers `provide_pgbouncer_service`, `is_pgbouncer_ready`.
- **`SqliteService` / `DuckDBService`**: `db_path: Path`, `.dsn`; context managers `provide_sqlite_service`, `provide_duckdb_service`.
- **`MailpitService`**: `http_port`, `.smtp_url`, `.web_url`, `.api_url`, `.connection_config`, `info()`, `list_messages()`, `search_messages()`, `get_message()`, `clear()`, `wait_for_messages()`.
- **`MailDotNullService`**: `starttls_port`, `smtps_port`, `http_port`, `MAILDOTNULL_PROVIDERS`, `provider_base_url()`, `send_provider_email()`, `list_messages()`, `get_message()`, `clear()`, `wait_for_messages()`, `set_error_testing()`, `reset_error_testing()`.
- **`OracleService` / `OracleADBService`**: `.easy_connect`, `grant_aq_privileges()`, `oracle_processes`, `.mtls_connection_config`, `build_wallet_zip(..., p12_only=False)`.
- **`MSSQLService` / `MySQLReplicationService` / `SpannerService`**: `ensure_login()`, `ensure_mssql_login()`, `provide_mysql_replication_service()`, `configure_spanner_emulator_client_guards(suppress_multiplexed_session_logs=True)`.
- **Object storage (`S3ServiceSupport`)**: `MinioService`, `RustfsService`, `SeaweedFSService`, and `GarageService` expose `.endpoint_url`, `.fsspec_kwargs`, `.obstore_kwargs`, and `.ensure_bucket(name)`. `AzureBlobService`, `FlociAWSService`, `FlociGCPService`, and `FlociAzureService` (`.connection_string`, `.ensure_container()`) also expose `.fsspec_kwargs` and `.obstore_kwargs`.
- **`CloudflareService` / `RedpandaService` / `RabbitMQService` / `HardchargerService`**: `.r2_s3_endpoint_url`, `kv_put`/`get`, `r2_put`/`get`, `d1_query`; `bootstrap_servers`; `.amqp_url`, `.management_url`; `.uri`, `.connection_kwargs`.
