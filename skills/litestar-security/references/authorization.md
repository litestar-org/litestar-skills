# Authorization Reference

Contents:

- [Snapshot and Resolver](#snapshot-and-resolver)
- [Predicates and Combinators](#predicates-and-combinators)
- [Path-Bound Tenant Checks](#path-bound-tenant-checks)
- [Custom Predicates](#custom-predicates)
- [Step-Up Assurance and Dependencies](#step-up-assurance-and-dependencies)

## Snapshot and Resolver

`AuthorizationSnapshot` is resolved once per request. Mapping fields (`tenant_roles`, `resources`, `attributes`) use `FrozenDict` (`dict` subclass), so snapshots serialize with `json.dumps` and `msgspec.json.encode`.

| Field | Holds |
| --- | --- |
| `roles` / `scopes` / `capabilities` | Global `frozenset[str]` grants |
| `tenant_roles` | Roles per tenant (`Mapping[str, frozenset[str]]`) |
| `tenant_ids` | Tenants the principal belongs to (`frozenset[str]`) |
| `resources` | `frozenset[ResourcePermission]` |
| `attributes` | Application extras (`Mapping[str, object]`) |

Configure `SecurityConfig(authorization_resolver=...)` with async `resolve(principal)` returning `AuthorizationSnapshot`, `InvalidCredentials`, or `VerificationUnavailable`. Project roles already loaded on `principal.user` without extra queries, and expand hierarchical workspace roles additively:

```python
from litestar_security import AuthorizationSnapshot, InvalidCredentials, Principal

WORKSPACE_ROLE_EXPANSION = {
    "MEMBER": frozenset({"member"}),
    "ADMIN": frozenset({"member", "admin"}),
}


class AppAuthorizationResolver:
    __slots__ = ()

    async def resolve(self, principal: Principal[User]) -> AuthorizationSnapshot | InvalidCredentials:
        if not principal.is_authenticated:
            return AuthorizationSnapshot()
        if principal.user is None:
            return InvalidCredentials()
        user = principal.user
        tenant_roles: dict[str, frozenset[str]] = {}
        for membership in user.workspaces:
            roles = WORKSPACE_ROLE_EXPANSION.get(membership.role.upper(), frozenset({"member"}))
            if membership.is_owner:
                roles |= {"admin", "owner"}
            tenant_roles[str(membership.workspace_id)] = roles
        return AuthorizationSnapshot(
            roles=frozenset(role.slug for role in user.roles),
            scopes=frozenset(user.scopes),
            tenant_roles=tenant_roles,
        )
```

Credential restrictions intersect on top of the resolved snapshot via `resolve_authorization(snapshot, restrictions)`, so a scoped API key cannot exceed the account's grants.

## Predicates and Combinators

| Predicate | Signature | Checks |
| --- | --- | --- |
| `requires_authenticated()` | — | Verified, non-anonymous principal |
| `requires_role(role)` | `str` | Global role membership |
| `requires_scope(scope)` | `str` | Scope grant |
| `requires_capability(capability)` | `str` | Capability grant |
| `requires_tenant(*, tenant_parameter="tenant_id")` | keyword | Path tenant in principal's tenants |
| `requires_tenant_role(*, tenant_parameter="tenant_id", roles=...)` | keyword | Path tenant role membership |
| `requires_assurance(*, methods=(), traits=(), max_age=None, purpose=None)` | keyword | Recent or stronger evidence |

| Guard combinator (`guards=[...]`) | Mechanism combinator (`auth=`) |
| --- | --- |
| `requires_any_of(*predicates)` | `any_of(*mechanism_names)` |
| `requires_all_of(*predicates)` | `all_of(*mechanism_names)` |
| `requires_at_least(count, *predicates)` | `at_least(count, *mechanism_names)` |
| `requires_one_of(*predicates)` | — |

Passing a predicate to `any_of()` fails because it expects a mechanism name. Controller-level guards apply to every child handler; handler guards add rather than replace.

## Path-Bound Tenant Checks

`requires_tenant` and `requires_tenant_role` compare the path parameter against the server-resolved snapshot so URL tampering cannot widen access:

```python
from litestar import get
from litestar_security import (
    AuthorizationPredicate,
    required,
    requires_any_of,
    requires_role,
    requires_tenant_role,
)


def requires_workspace_role(*roles: str) -> AuthorizationPredicate:
    return requires_any_of(
        requires_role("full-access"),
        requires_tenant_role(tenant_parameter="workspace_id", roles=frozenset(roles)),
    )


@get("/workspaces/{workspace_id:str}/settings", auth=required(), guards=[requires_workspace_role("owner")])
async def workspace_settings(workspace_id: str) -> dict[str, str]:
    return {"workspace_id": workspace_id}
```

## Custom Predicates

Subclass `AuthorizationPredicate` and return `AuthorizationDecision` for synchronous domain checks:

```python
from typing import Any

from litestar.connection import ASGIConnection
from litestar_security import requires_any_of, requires_role
from litestar_security.guards import AuthorizationDecision, AuthorizationPredicate


class SelfSubjectPredicate(AuthorizationPredicate):
    __slots__ = ()

    def decide(self, connection: ASGIConnection[Any, Any, Any, Any]) -> AuthorizationDecision:
        principal = connection.scope.get("user")
        principal_id = getattr(principal, "id", None)
        if principal_id is None:
            return AuthorizationDecision(granted=False, authentication_required=True)
        subject = connection.path_params.get("user_id")
        return AuthorizationDecision(granted=subject is not None and str(subject) == str(principal_id))


requires_self_or_admin = requires_any_of(requires_role("full-access"), SelfSubjectPredicate())
```

## Step-Up Assurance and Dependencies

```python
from datetime import timedelta

from litestar_security import AssuranceTrait, requires_assurance

recent_mfa = requires_assurance(
    methods={"totp", "passkey"},
    traits={AssuranceTrait.USER_VERIFIED},
    max_age=timedelta(minutes=5),
)
```

`AssuranceTrait` values: `PHISHING_RESISTANT`, `USER_VERIFIED`, `HARDWARE_BACKED`. Verification outages fail closed as `503` instead of `403`.

| Dependency | Annotation | On anonymous |
| --- | --- | --- |
| `principal` | `NamedDependency[Principal[User]]` | Present, `is_authenticated=False` |
| `security_context` | `NamedDependency[SecurityContext]` | Present, empty evidence |
| `current_user` | `CurrentUser[User]` | Rejected (also rejects userless service principals) |
