-- =============================================================================
-- 10_ddl_rbac.sql
-- Purpose : Idempotently install application authentication and role tables.
-- Target  : MySQL 8.0, employee_oltp
-- =============================================================================

CREATE DATABASE IF NOT EXISTS employee_oltp
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;

USE employee_oltp;

CREATE TABLE IF NOT EXISTS Roles (
    role_id   TINYINT UNSIGNED NOT NULL AUTO_INCREMENT,
    role_name VARCHAR(32)      NOT NULL,
    PRIMARY KEY (role_id),
    UNIQUE KEY uq_roles_name (role_name),
    CONSTRAINT chk_roles_name CHECK (
        role_name IN ('admin', 'hr', 'project_manager', 'analyst')
    )
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS Users (
    user_id       BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    username      VARCHAR(64)     NOT NULL,
    password_hash VARCHAR(255)    NOT NULL,
    role_id       TINYINT UNSIGNED NOT NULL,
    employee_id   INT             NULL,
    is_active     TINYINT(1)      NOT NULL DEFAULT 1,
    created_at    TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP,
    last_login_at TIMESTAMP       NULL DEFAULT NULL,
    PRIMARY KEY (user_id),
    UNIQUE KEY uq_users_username (username),
    KEY idx_users_role (role_id),
    CONSTRAINT fk_users_role
        FOREIGN KEY (role_id) REFERENCES Roles (role_id)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,
    CONSTRAINT fk_users_employee
        FOREIGN KEY (employee_id) REFERENCES Employees (employee_id)
        ON UPDATE CASCADE
        ON DELETE SET NULL,
    CONSTRAINT chk_users_active CHECK (is_active IN (0, 1))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO Roles (role_name)
VALUES ('admin'), ('hr'), ('project_manager'), ('analyst')
ON DUPLICATE KEY UPDATE role_name = VALUES(role_name);
