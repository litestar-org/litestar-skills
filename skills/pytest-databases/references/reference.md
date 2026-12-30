# Relational, Embedded, and Core Reference

Relational and embedded plugin modules (20 of the 39 modules) plus core `pytest_databases` runtime exports. For cache, search, storage, broker, email, cloud emulators, and service method details, see [reference-services.md](reference-services.md).

## Relational and Embedded Modules

| Integration | Module | Service class(es) | Service fixtures | Key config fixtures |
| --- | --- | --- | --- | --- |
| PostgreSQL | `docker.postgres` | `PostgresService`, `ExternalPostgresService`, `PostgresReplicationService` | `postgres_service`, `postgres_11_service`–`postgres_19_service`, `postgres_logical_service`, `postgres_replication_service`, `postgres_external_service` | `postgres_host`, `postgres_user`, `postgres_password`, `postgres_database`, `postgres_port`, `postgres_11_port`–`postgres_19_port`, `postgres_logical_port`, `postgres_replication_{primary,replica}_port`, `postgres_image` (`postgres:19`), `postgres_gucs`, `postgres_init_sql`, `postgres_command`, `postgres_template_*` |
| pgvector | `docker.postgres` | `PostgresService` | `pgvector_service`, `pgvector_13_service`–`pgvector_19_service` | `pgvector_port`, `pgvector_image` (`pgvector/pgvector:pg19`), `pgvector_command`, `pgvector_shm_size`, `pgvector_template_*`, `xdist_pgvector_isolation_level` |
| ParadeDB | `docker.postgres` | `PostgresService` | `paradedb_service`, `paradedb_15_service`–`paradedb_19_service` | `paradedb_port`, `paradedb_image` (`paradedb/paradedb:latest-pg19`), `paradedb_command`, `paradedb_shm_size`, `paradedb_template_*`, `xdist_paradedb_isolation_level` |
| AlloyDB Omni | `docker.postgres` | `PostgresService` | `alloydb_omni_service`, `alloydb_omni_15_service`–`alloydb_omni_18_service` | `alloydb_omni_port`, `alloydb_omni_image` (`gcr.io/alloydb-omni/alloydbomni:18`), `alloydb_omni_command`, `alloydb_omni_legacy_command`, `alloydb_omni_shm_size`, `alloydb_omni_template_*`, `xdist_alloydb_omni_isolation_level` |
| PgBouncer | `docker.pgbouncer` | `PgBouncerService` | `pgbouncer_service`, `pgbouncer_transaction_service`, `pgbouncer_statement_service` | `pgbouncer_image` (`edoburu/pgbouncer:v1.26.1-p1`), `pgbouncer_pool_mode` (`"transaction"`), `pgbouncer_port` |
| Embedded Postgres | `embedded.postgres` | `EmbeddedPostgresService` | `embedded_postgres_service` | `embedded_postgres_{user,database,port,bin_dir,conf,init_sql,initdb_args,locale,startup_timeout}`, `embedded_postgres_template_*` |
| Embedded SQLite | `embedded.sqlite` | `SqliteService` | `sqlite_service`, `sqlite_function_service` | Per-worker temp dir (`tmp_path_factory.getbasetemp()`) |
| Embedded DuckDB | `embedded.duckdb` | `DuckDBService` | `duckdb_service`, `duckdb_function_service` | Per-worker temp dir (`tmp_path_factory.getbasetemp()`) |
| CockroachDB | `docker.cockroachdb` | `CockroachDBService` | `cockroachdb_service` | `cockroachdb_image`, `cockroachdb_driver_opts` |
| YugabyteDB | `docker.yugabyte` | `YugabyteService` | `yugabyte_service` | `yugabyte_{image,user,password,database}` |
| Doltgres | `docker.doltgres` | `DoltgresService` | `doltgres_service` | `doltgres_{image,user,password,root_password,database,port}` |
| MySQL | `docker.mysql` | `MySQLService`, `MySQLReplicationService` | `mysql_service`, `mysql_{56,57,8,84,96,97,2610}_service`, `mysql_replication_service` | `mysql_image` (`mysql:8.4`), `mysql_{user,password,root_password,database,port,platform}`, `mysql_replication_{primary,replica}_port` |
| MariaDB | `docker.mariadb` | `MariaDBService` | `mariadb_service`, `mariadb_{113,114,118,122,123,130,131}_service` | `mariadb_image` (`mariadb:11.4`), `mariadb_{user,password,root_password,database,port}` |
| Dolt | `docker.dolt` | `DoltService` | `dolt_service` | `dolt_{image,user,password,root_password,database,platform}` |
| Oracle & ADB-Free | `docker.oracle` | `OracleService`, `OracleADBService` | `oracle_service`, `oracle_18c_service`, `oracle_26ai_service`, `oracle_23ai_service` (alias), `oracle_adb_service` | `oracle_{18c,26ai}_{image,service_name,port}`, `oracle_{port,user,password,system_password,processes,startup_timeout}`, `oracle_adb_{image,workload_type,hostname,tz,wallet_password,password,admin_password,wallet_dir,volumes,filesystemio_options,devices,port,startup_timeout}` |
| SQL Server | `docker.mssql` | `MSSQLService` | `mssql_service`, `mssql_{2022,2025}_service` | `mssql_{image,2022_image,2025_image,user,password,database,port}` |
| IBM Db2 | `docker.db2` | `Db2Service` | `db2_service` | `db2_{image,username,password,dbname,port,4k_device_support,activate_database,ipc_mode,volumes,startup_timeout}` |
| Sybase ASE | `docker.sybase` | `SybaseService` | `sybase_service` | `sybase_{image,user,password,database,port,startup_timeout,enable_monitoring,freetds_alias}` |
| SAP SQL Anywhere | `docker.sqlanywhere` | `SQLAnywhereService` | `sqlanywhere_service` | `sqlanywhere_{image,user,password,database,server,startup_timeout,client_libs}` |
| Teradata Vantage | `docker.teradata` | `TeradataService`, `ExternalTeradataService` | `teradata_service`, `teradata_external_service` | `teradata_{image,external_host,external_port,port,user,password,database,logmech,logdata,sslmode,encryptdata,tmode,startup_timeout,service_environment}` |
| GizmoSQL | `docker.gizmosql` | `GizmoSQLService` | `gizmosql_service`, `gizmosql_{duckdb,sqlite}_service` | `gizmosql_{image,username,password}` |
| Hardcharger | `docker.hardcharger` | `HardchargerService` | `hardcharger_service` | `hardcharger_{image,username,password}` |
| Snowflake | `docker.snowflake` | `SnowflakeService` | `snowflake_service` | `snowflake_{image,user,password,account,database,schema,warehouse,role,wire_compat}` |

## Core Runtime Exports (`pytest_databases`)

| Export | Kind | Purpose |
| --- | --- | --- |
| `container_runtime` | `session` fixture | `ContainerRuntimeConfig` (`kind`, `endpoint`, `source`, `context_name`, `environment`, `timeout`) |
| `container_client` / `docker_client` | `session` fixture | Connected Docker SDK client for the active runtime |
| `container_service` / `docker_service` | `session` fixture | `ContainerService` (`run`, `ensure_network`, `resolve_port`, `temp_dir`, `standalone()`) |
| `postgres_any_service` | `session` fixture | Registered once in `_service.py`; dispatches to Docker or embedded Postgres via `--postgres-backend` |
| `ServiceReadinessTimeoutError` | exception | Subclasses `TimeoutError` and `ValueError` |
| `register_plugins(config, *plugins)` | helper | Dynamically load provider plugins from a subdirectory `conftest.py` |
| `resolve_postgres_backend(config)` | helper | Resolve `"docker"` or `"embedded"` for `postgres_any_service` |
| `should_skip_unavailable_runtime(config)` | helper | Check `--skip-unavailable-runtime` / INI / env |
| `remove_owned_networks`, `has_active_owner_sessions` | helpers | Clean up managed networks and inspect active session leases |
| `send_http_request`, `create_s3_bucket` | helpers | Proxy-free stdlib HTTP and AWS SigV4 bucket creation |
| `copy_to_container`, `copy_from_container`, `exec_container_command`, `get_container_internal_ip` | helpers | Tar transfers, command exec, and bridge IP lookup (`pytest_databases.types`) |
