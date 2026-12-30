# Model Definition Patterns

- [Basic Model and Relationships](#basic-model-and-relationships)
- [Deferred Loading Groups](#deferred-loading-groups)
- [Read-Only Subquery Projections (`SQLQuery`)](#read-only-subquery-projections-sqlquery)
- [Joined-Table Polymorphic Inheritance](#joined-table-polymorphic-inheritance)
- [Column Types Cross-Reference](#column-types-cross-reference)
- [SQLModel Compatibility](#sqlmodel-compatibility)

For PK base classes, `AuditColumnsIndexed`, `SlugKey`, and `UniqueMixin`, see [bases.md](bases.md). `from __future__ import annotations` is supported in model modules in `1.12+`.

## Basic Model and Relationships

```python
from __future__ import annotations

from uuid import UUID

from advanced_alchemy.base import UUIDAuditBase, orm_registry
from sqlalchemy import Column, ForeignKey, String, Table
from sqlalchemy.orm import Mapped, mapped_column, relationship

user_role_table = Table(
    "user_role",
    orm_registry.metadata,
    Column("user_id", ForeignKey("user_account.id", ondelete="CASCADE"), primary_key=True),
    Column("role_id", ForeignKey("role.id", ondelete="CASCADE"), primary_key=True),
)


class Team(UUIDAuditBase):
    __tablename__ = "team"

    name: Mapped[str] = mapped_column()
    members: Mapped[list[User]] = relationship(
        back_populates="team",
        lazy="selectin",
        cascade="all, delete",
    )


class Role(UUIDAuditBase):
    __tablename__ = "role"

    name: Mapped[str] = mapped_column(unique=True)
    users: Mapped[list[User]] = relationship(
        secondary=user_role_table,
        back_populates="roles",
        lazy="selectin",
    )


class User(UUIDAuditBase):
    __tablename__ = "user_account"

    email: Mapped[str] = mapped_column(unique=True, index=True)
    username: Mapped[str | None] = mapped_column(String(length=30), unique=True, index=True, default=None)
    team_id: Mapped[UUID | None] = mapped_column(ForeignKey("team.id", ondelete="CASCADE"), default=None)

    team: Mapped[Team | None] = relationship(back_populates="members", lazy="selectin")
    roles: Mapped[list[Role]] = relationship(secondary=user_role_table, back_populates="users", lazy="selectin")
```

Set `uniquify = True` on repositories querying joined many-to-many graphs when using `joinedload`.

## Deferred Loading Groups

Defer large or security-sensitive columns so default queries omit them until explicitly requested:

```python
from advanced_alchemy.base import UUIDAuditBase
from sqlalchemy.orm import Mapped, mapped_column, undefer_group


class Account(UUIDAuditBase):
    __tablename__ = "account"

    email: Mapped[str] = mapped_column(unique=True)
    hashed_password: Mapped[str] = mapped_column(deferred_group="security_sensitive")
    totp_secret: Mapped[str | None] = mapped_column(deferred_group="security_sensitive", default=None)


# Load on demand:
# user = await service.get(user_id, load=[undefer_group("security_sensitive")])
```

## Read-Only Subquery Projections (`SQLQuery`)

Map aggregate or window-function subqueries as `viewonly=True` relationships and flatten scalars with `AssociationProxy`:

```python
from uuid import UUID

from advanced_alchemy.base import SQLQuery, UUIDAuditBase
from sqlalchemy import ForeignKey, and_, func, select
from sqlalchemy.ext.associationproxy import AssociationProxy, association_proxy
from sqlalchemy.orm import Mapped, mapped_column, relationship


class Project(UUIDAuditBase):
    __tablename__ = "project"

    name: Mapped[str] = mapped_column(index=True)
    active_member_count: AssociationProxy[int] = association_proxy("member_stats", "active_members")


class ProjectMember(UUIDAuditBase):
    __tablename__ = "project_member"

    project_id: Mapped[UUID] = mapped_column(ForeignKey("project.id", ondelete="cascade"))
    user_id: Mapped[UUID] = mapped_column(ForeignKey("user_account.id", ondelete="cascade"))


class ProjectReport(UUIDAuditBase):
    __tablename__ = "project_report"

    project_id: Mapped[UUID] = mapped_column(ForeignKey("project.id", ondelete="cascade"))
    status: Mapped[str] = mapped_column()


class LatestProjectReport(SQLQuery):
    __table__ = select(
        ProjectReport,
        func.row_number()
        .over(order_by=ProjectReport.created_at.desc(), partition_by=ProjectReport.project_id)
        .label("report_index"),
    ).alias("latest_project_reports")


class ProjectMemberCount(SQLQuery):
    __table__ = (
        select(
            Project.id.label("project_id"),
            func.count(ProjectMember.id).label("active_members"),
        )
        .join_from(Project, ProjectMember, onclause=Project.id == ProjectMember.project_id, isouter=True)
        .group_by(Project.id)
    ).alias("project_member_count")
    project_id: UUID
    active_members: int


Project.latest_report = relationship(
    LatestProjectReport,
    primaryjoin=and_(LatestProjectReport.project_id == Project.id, LatestProjectReport.report_index == 1),
    viewonly=True,
    lazy="joined",
    uselist=False,
)
Project.member_stats = relationship(
    ProjectMemberCount,
    primaryjoin=ProjectMemberCount.project_id == Project.id,
    foreign_keys=ProjectMemberCount.project_id,
    viewonly=True,
    lazy="joined",
    innerjoin=True,
    uselist=False,
)
```

For multi-column grouping on `SQLQuery`, set `__mapper_args__ = {"primary_key": [__table__.c.col_a, __table__.c.col_b]}`.

## Joined-Table Polymorphic Inheritance

Combine joined-table polymorphism with `AssociationProxy` to flatten parent fields onto child models for `service.to_schema()`:

```python
from uuid import UUID

from advanced_alchemy.base import UUIDAuditBase
from sqlalchemy import ForeignKey
from sqlalchemy.ext.associationproxy import AssociationProxy, association_proxy
from sqlalchemy.orm import Mapped, mapped_column, relationship


class Strategy(UUIDAuditBase):
    __tablename__ = "strategy"

    name: Mapped[str] = mapped_column()


class EvaluationRule(UUIDAuditBase):
    __tablename__ = "evaluation_rule"
    __mapper_args__ = {"polymorphic_identity": "evaluation_rule", "polymorphic_on": "rule_type"}

    strategy_id: Mapped[UUID] = mapped_column(ForeignKey("strategy.id", ondelete="cascade"))
    strategy_name: AssociationProxy[str] = association_proxy("strategy", "name")
    rule_type: Mapped[str]
    name: Mapped[str]
    strategy: Mapped[Strategy] = relationship(lazy="joined", innerjoin=True, viewonly=True, uselist=False)


class EffortRule(EvaluationRule):
    __tablename__ = "effort_rule"
    __mapper_args__ = {"polymorphic_identity": "effort_rule"}

    id: Mapped[UUID] = mapped_column(ForeignKey("evaluation_rule.id"), primary_key=True)
    hours_per_unit: Mapped[float] = mapped_column(default=1.0)
```

## Column Types Cross-Reference

- Use [types.md](types.md) for `DateTimeUTC`, `GUID`, `JsonB`, `ORA_JSONB`, `BigIntIdentity`, `EncryptedString` / `EncryptedText`, `PasswordHash`, `Bool`, `Vector`, `TOTPSecret`, and `OneTimeCode`.
- Use [storage.md](storage.md) for `FileObject`, `FileObjectList`, `StoredObject`, `ObstoreBackend`, and `FSSpecBackend`.
- For synchronous signed URL access on an async storage backend from a `@hybrid_property`, wrap `self.file.sign_async` with `advanced_alchemy.utils.sync_tools.await_`.

## SQLModel Compatibility

Advanced Alchemy accepts SQLModel `table=True` models directly. Schema-only SQLModel classes have no SQLAlchemy mapper and are treated as input schemas.

```python
from advanced_alchemy.repository import SQLAlchemyAsyncRepository
from sqlmodel import Field, SQLModel


class Hero(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str


class HeroRepository(SQLAlchemyAsyncRepository[Hero]):
    model_type = Hero
```

Repositories and services serialize mapped SQLModel objects via `model_to_dict()`. Create SQLModel tables from `SQLModel.metadata`; Advanced Alchemy base mixins do not apply to unrelated SQLModel bases.
