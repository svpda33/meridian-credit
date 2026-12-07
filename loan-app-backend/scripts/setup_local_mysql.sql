-- Meridian Credit — Safe Local MySQL 8 Setup Script
-- Run as an existing privileged local MySQL administrator (e.g., via MySQL Workbench or mysql CLI):
--   mysql -u root -p < scripts/setup_local_mysql.sql
-- IMPORTANT: Replace 'CHANGE_THIS_LOCAL_DEV_PASSWORD' before executing.
-- This script NEVER drops existing databases or user data.

CREATE DATABASE IF NOT EXISTS meridian_credit_dev
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

CREATE DATABASE IF NOT EXISTS meridian_credit_test
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

CREATE USER IF NOT EXISTS 'meridian_app'@'localhost'
  IDENTIFIED BY 'CHANGE_THIS_LOCAL_DEV_PASSWORD';

CREATE USER IF NOT EXISTS 'meridian_app'@'127.0.0.1'
  IDENTIFIED BY 'CHANGE_THIS_LOCAL_DEV_PASSWORD';

GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, INDEX, ALTER, REFERENCES, CREATE TEMPORARY TABLES
  ON meridian_credit_dev.* TO 'meridian_app'@'localhost';

GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, INDEX, ALTER, REFERENCES, CREATE TEMPORARY TABLES
  ON meridian_credit_test.* TO 'meridian_app'@'localhost';

GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, INDEX, ALTER, REFERENCES, CREATE TEMPORARY TABLES
  ON meridian_credit_dev.* TO 'meridian_app'@'127.0.0.1';

GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, INDEX, ALTER, REFERENCES, CREATE TEMPORARY TABLES
  ON meridian_credit_test.* TO 'meridian_app'@'127.0.0.1';

FLUSH PRIVILEGES;

SELECT VERSION() AS mysql_version, 'meridian_credit_dev and meridian_credit_test ready' AS status;
