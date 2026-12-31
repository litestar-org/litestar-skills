# Object Storage (`FileObject` / `StoredObject`)

- [Backends and `StorageRegistry`](#backends-and-storageregistry)
- [`FileObject` API and Presigned URLs](#fileobject-api-and-presigned-urls)
- [`StoredObject` Column Type](#storedobject-column-type)
- [Transaction-Tracked Lifecycle](#transaction-tracked-lifecycle)
- [Pydantic Integration and Backend Protocol](#pydantic-integration-and-backend-protocol)

Install `advanced-alchemy[obstore]` (preferred) or `advanced-alchemy[fsspec]` (fallback). Metadata is stored as JSON/JSONB in the database while bytes live in object storage.

## Backends and `StorageRegistry`

`storages` (`StorageRegistry`) is a process-wide singleton (`register_backend`, `get_backend`, `is_registered`, `registered_backends`, `unregister_backend`, `clear_backends`). Default class is `ObstoreBackend` when `obstore` is installed, else `FSSpecBackend`.

```python
from advanced_alchemy.types.file_object import storages
from advanced_alchemy.types.file_object.backends.obstore import ObstoreBackend
from obstore.store import AzureStore, GCSStore, LocalStore, S3Store

storages.register_backend(ObstoreBackend(key="local", fs=LocalStore(prefix="/data/uploads")))
storages.register_backend(ObstoreBackend(key="s3", fs=S3Store(bucket="my-bucket", region="us-east-1")))
storages.register_backend(ObstoreBackend(key="gcs", fs=GCSStore(bucket="my-bucket")))
storages.register_backend(ObstoreBackend(key="azure", fs=AzureStore(container="uploads", account_name="acct")))
storages.register_backend(ObstoreBackend(key="auto", fs="s3://my-bucket"))
storages.register_backend("s3://my-bucket/uploads", key="shorthand")
```

Alternative `FSSpecBackend` (accepts `prefix=`, wraps sync filesystems with `asyncio.to_thread()`):

```python
from advanced_alchemy.types.file_object import storages
from advanced_alchemy.types.file_object.backends.fsspec import FSSpecBackend

storages.register_backend(FSSpecBackend(key="gcs-data", fs="gcs", prefix="my-bucket/data", token="google_default"))
```

- `ObstoreBackend` stringifies metadata values and skips attributes on `LocalStore`.
- `FSSpecBackend` does **not** support `for_upload=True` in `sign()` / `sign_async()`.

## `FileObject` API and Presigned URLs

Provide either `content=` (bytes) or `source_path=`, never both.

```python
from advanced_alchemy.types.file_object import FileObject

avatar = FileObject(
    backend="s3",
    filename="avatars/user123.jpg",
    content=uploaded_bytes,
    content_type="image/jpeg",
    metadata={"user_id": "123"},
)
await avatar.save_async(use_multipart=True, chunk_size=10 * 1024 * 1024, max_concurrency=8)
data: bytes = await avatar.get_content_async()
download_url = await avatar.sign_async(expires_in=3600)
upload_url = await avatar.sign_async(for_upload=True, expires_in=900)
avatar.update_metadata({"processed": True})
payload = avatar.to_dict()
await avatar.delete_async()
```

Sync equivalents: `save()`, `get_content()`, `sign()`, `delete()`. Key properties: `filename`/`path`, `backend`, `content_type`, `protocol`, `size`, `etag`, `last_modified`, `checksum`, `version_id`, `metadata`, `has_pending_data`.

## `StoredObject` Column Type

```python
from advanced_alchemy.base import UUIDAuditBase
from advanced_alchemy.types.file_object import FileObject, FileObjectList, StoredObject
from sqlalchemy.orm import Mapped, mapped_column


class Document(UUIDAuditBase):
    __tablename__ = "document"

    avatar: Mapped[FileObject | None] = mapped_column(StoredObject(backend="s3"), default=None)
    attachments: Mapped[FileObjectList | None] = mapped_column(
        StoredObject(backend="s3", multiple=True),
        default=None,
    )
```

`FileObjectList` is a `MutableList[FileObject]` that notifies the tracker on `.append()`, `.pop()`, and replacement. `StoredObject.__repr__()`, `StoredObject.storage_key`, `StoredObject._static_cache_key`, and `FileObject` `repr()` / equality / hashing / `to_dict()` read the backend key directly without a `StorageRegistry` lookup (`1.13+`), so Alembic autogenerate and printing work before backends are registered.

## Transaction-Tracked Lifecycle

1. **`before_flush`**: Scans new, dirty, and deleted instances with `StoredObject` columns (`1.13+` defers tracker creation until a `StoredObject` column is present and avoids idle `asyncio.create_task()` on plain commits).
2. **`after_commit`**: Executes pending saves, then pending deletes.
3. **`after_rollback`**: Cleans up files written during the rolled-back transaction.

Control flags:

- Error policy (default `raise_on_error=True`): `session.info["file_object_raise_on_error"] = False` or `SQLAlchemy*Config(file_object_raise_on_error=False)`.
- Disable listener: `session.info["enable_file_object_listener"] = False`, engine `execution_options={"enable_file_object_listener": False}`, or `SQLAlchemy*Config(enable_file_object_listener=False)`.

## Pydantic Integration and Backend Protocol

`FileObject` implements `__get_pydantic_core_schema__`, validating instances or dicts with `filename` and `backend` and serializing via `to_dict()`.

Custom `StorageBackend` implementations provide sync + async methods: `get_content`, `get_content_async`, `save_object`, `save_object_async`, `delete_object`, `delete_object_async`, `sign`, `sign_async`.
