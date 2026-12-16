"""Thread-safe Singleton MySQL database connection manager.

Manages reusable per-schema MySQL connections via ``mysql.connector`` using
validated settings from ``src.config``. Designed so ``DatabaseConnection``
remains a strict Singleton while future manager subclasses remain independent
instances that delegate database access to the shared Singleton.
"""

from __future__ import annotations

import logging
import threading
from contextlib import contextmanager
from typing import Any, Iterator, Sequence

import mysql.connector
from mysql.connector import Error as MySQLError

from src.config import DatabaseConfig, load_config

logger = logging.getLogger(__name__)


class DatabaseError(RuntimeError):
    """Raised when a MySQL connection or query fails without exposing secrets."""

    def __init__(self, message: str, *, error_code: int | None = None) -> None:
        super().__init__(message)
        self.error_code = error_code


class DatabaseConnection:
    """Singleton manager for MySQL connections across staging, OLTP, and DWH."""

    _instance: DatabaseConnection | None = None
    _lock: threading.Lock = threading.Lock()

    def __new__(cls, *args: Any, **kwargs: Any) -> DatabaseConnection:
        if cls is DatabaseConnection:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
                return cls._instance
        return super().__new__(cls)

    def __init__(self, config: DatabaseConfig | None = None) -> None:
        if type(self) is DatabaseConnection and getattr(self, "_initialized", False):
            return
        if type(self) is DatabaseConnection:
            self._config: DatabaseConfig = config or load_config()
            # Key connections by (thread_id, schema_alias) so concurrent Streamlit
            # script-runner threads never share one CMySQLConnection socket.
            self._connections: dict[tuple[int, str], Any] = {}
            self._conn_lock: threading.Lock = threading.Lock()
            self._last_rowcount: int = 0
            self._initialized = True

    @classmethod
    def get_instance(cls, config: DatabaseConfig | None = None) -> DatabaseConnection:
        """Return the shared Singleton DatabaseConnection instance."""
        return cls(config=config)

    @classmethod
    def reset_instance(cls) -> None:
        """Close open connections and reset the Singleton (primarily for tests)."""
        with cls._lock:
            if cls._instance is not None:
                try:
                    cls._instance.close_all()
                finally:
                    cls._instance = None

    @property
    def db(self) -> DatabaseConnection:
        """Return the underlying Singleton instance (safe for manager subclasses)."""
        return self if type(self) is DatabaseConnection else DatabaseConnection.get_instance()

    @property
    def config(self) -> DatabaseConfig:
        """Return the active DatabaseConfig."""
        return self.db._config

    @property
    def last_rowcount(self) -> int:
        """Return rowcount from the most recent write operation."""
        return self.db._last_rowcount

    def _open_connection(self, schema: str) -> Any:
        """Open a fresh MySQL connection for the requested logical schema."""
        cfg = self.config
        db_name = cfg.schema_name(schema)
        connect_kwargs: dict[str, Any] = {
            "host": cfg.host,
            "port": cfg.port,
            "user": cfg.user,
            "password": cfg.password,
            "database": db_name,
            "autocommit": False,
            "connection_timeout": 30,
        }
        if cfg.ssl_ca:
            connect_kwargs["ssl_ca"] = cfg.ssl_ca
            connect_kwargs["ssl_verify_cert"] = True

        try:
            conn = mysql.connector.connect(**connect_kwargs)
            logger.debug("Opened MySQL connection to %s:%s/%s", cfg.host, cfg.port, db_name)
            return conn
        except MySQLError as exc:
            logger.error(
                "MySQL connection failed for %s:%s/%s (%s)",
                cfg.host,
                cfg.port,
                db_name,
                getattr(exc, "errno", "unknown"),
            )
            raise DatabaseError(
                f"Unable to connect to MySQL at {cfg.host}:{cfg.port} (schema='{db_name}'): {exc.msg}",
                error_code=getattr(exc, "errno", None),
            ) from exc

    def get_connection(self, schema: str = "oltp") -> Any:
        """Return an active reusable connection for the current thread and ``schema``."""
        singleton = self.db
        key = str(schema).strip().lower()
        singleton.config.schema_name(key)  # Validate schema alias early
        conn_key = (threading.get_ident(), key)

        with singleton._conn_lock:
            conn = singleton._connections.get(conn_key)
            if conn is not None:
                try:
                    if conn.is_connected():
                        conn.ping(reconnect=True, attempts=1, delay=0)
                        return conn
                except MySQLError:
                    logger.warning("Stale MySQL connection detected for schema '%s'; reconnecting.", key)
                try:
                    conn.close()
                except Exception:
                    pass
                singleton._connections.pop(conn_key, None)

            new_conn = singleton._open_connection(key)
            singleton._connections[conn_key] = new_conn
            return new_conn

    @contextmanager
    def get_cursor(self, schema: str = "oltp", dictionary: bool = False) -> Iterator[Any]:
        """Yield a MySQL cursor and ensure it is always closed afterwards."""
        conn = self.get_connection(schema=schema)
        cursor = conn.cursor(dictionary=dictionary)
        try:
            yield cursor
        finally:
            cursor.close()

    @contextmanager
    def transaction(self, schema: str = "oltp", dictionary: bool = True) -> Iterator[Any]:
        """Execute multiple SQL statements atomically with commit/rollback and cursor cleanup."""
        singleton = self.db
        conn = singleton.get_connection(schema=schema)
        cursor = conn.cursor(dictionary=dictionary)
        try:
            yield cursor
            conn.commit()
        except MySQLError as exc:
            try:
                conn.rollback()
            except Exception:
                pass
            logger.error("Transaction failed on schema '%s': %s", schema, exc.msg)
            raise DatabaseError(
                f"Transaction failed on schema '{schema}': {exc.msg}",
                error_code=getattr(exc, "errno", None),
            ) from exc
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            raise
        finally:
            cursor.close()

    def execute_query(
        self,
        sql: str,
        params: Sequence[Any] | dict[str, Any] | None = None,
        schema: str = "oltp",
    ) -> list[dict[str, Any]]:
        """Execute a parameterized SELECT query and return rows as dictionaries."""
        conn = self.get_connection(schema=schema)
        was_in_tx = bool(getattr(conn, "in_transaction", False))
        with self.get_cursor(schema=schema, dictionary=True) as cursor:
            try:
                cursor.execute(sql, params or ())
                return list(cursor.fetchall())
            except MySQLError as exc:
                logger.error("Query execution failed on schema '%s': %s", schema, exc.msg)
                raise DatabaseError(
                    f"Query failed on schema '{schema}': {exc.msg}",
                    error_code=getattr(exc, "errno", None),
                ) from exc
            finally:
                # End any implicit REPEATABLE READ snapshot opened by this SELECT so
                # subsequent reads on the same thread see commits made by other threads.
                if not was_in_tx and bool(getattr(conn, "in_transaction", False)):
                    try:
                        conn.rollback()
                    except MySQLError:
                        pass

    def execute_write(
        self,
        sql: str,
        params: Sequence[Any] | dict[str, Any] | None = None,
        schema: str = "oltp",
    ) -> int:
        """Execute a parameterized INSERT/UPDATE/DELETE and commit, returning lastrowid."""
        singleton = self.db
        conn = singleton.get_connection(schema=schema)
        cursor = conn.cursor()
        try:
            cursor.execute(sql, params or ())
            conn.commit()
            singleton._last_rowcount = int(cursor.rowcount)
            return int(cursor.lastrowid or 0)
        except MySQLError as exc:
            try:
                conn.rollback()
            except Exception:
                pass
            logger.error("Write execution failed on schema '%s': %s", schema, exc.msg)
            raise DatabaseError(
                f"Write operation failed on schema '{schema}': {exc.msg}",
                error_code=getattr(exc, "errno", None),
            ) from exc
        finally:
            cursor.close()

    def call_procedure(
        self,
        name: str,
        args: Sequence[Any] = (),
        schema: str = "oltp",
    ) -> list[dict[str, Any]]:
        """Call a MySQL stored procedure with arguments and return any result rows."""
        singleton = self.db
        conn = singleton.get_connection(schema=schema)
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.callproc(name, tuple(args))
            results: list[dict[str, Any]] = []
            for result_set in cursor.stored_results():
                results.extend(result_set.fetchall())
            conn.commit()
            return results
        except MySQLError as exc:
            try:
                conn.rollback()
            except Exception:
                pass
            logger.error("Stored procedure '%s' failed on schema '%s': %s", name, schema, exc.msg)
            raise DatabaseError(
                f"Stored procedure '{name}' failed on schema '{schema}': {exc.msg}",
                error_code=getattr(exc, "errno", None),
            ) from exc
        finally:
            cursor.close()

    def close(self, schema: str | None = None) -> None:
        """Close connections for a specific schema (all threads), or all connections if None."""
        if schema is None:
            self.close_all()
            return
        singleton = self.db
        key = str(schema).strip().lower()
        with singleton._conn_lock:
            for conn_key in [k for k in singleton._connections if k[1] == key]:
                conn = singleton._connections.pop(conn_key, None)
                if conn is not None:
                    try:
                        if conn.is_connected():
                            conn.close()
                    except MySQLError:
                        pass

    def close_all(self) -> None:
        """Close all managed MySQL connections cleanly across all threads."""
        singleton = self.db
        with singleton._conn_lock:
            for (_, key), conn in list(singleton._connections.items()):
                try:
                    if conn.is_connected():
                        conn.close()
                except MySQLError:
                    logger.warning("Ignored error while closing connection '%s'.", key)
            singleton._connections.clear()
