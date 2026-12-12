-- Substitute the private source IPv4 address of VM-alpha for __SL_VM_PRIVATE_IP__.
-- OCI MySQL HeatWave provisioning for SimpleLogin (run as the managed
-- instance administrator; passwords are supplied by the operator and must
-- never be committed).
--
-- Prerequisites that cannot be expressed in SQL:
--   * Reuse VM-alpha's private connection to the shared HeatWave endpoint.
--     Keep other applications' access intact. Never expose 3306 publicly.
--   * Confirm the endpoint accepts TLS and obtain its CA bundle for
--     the application and the local Postfix domain sync service.

CREATE DATABASE IF NOT EXISTS simplelogin
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;

CREATE USER IF NOT EXISTS 'sl_app'@'%' IDENTIFIED BY '__SL_APP_PASSWORD__' REQUIRE SSL;
ALTER USER 'sl_app'@'%'
  REQUIRE SSL
  WITH MAX_USER_CONNECTIONS 50
  PASSWORD EXPIRE NEVER
  ACCOUNT UNLOCK;
GRANT ALL PRIVILEGES ON simplelogin.* TO 'sl_app'@'%';

CREATE USER IF NOT EXISTS 'sl_postfix'@'__SL_VM_PRIVATE_IP__' IDENTIFIED BY '__SL_POSTFIX_PASSWORD__' REQUIRE SSL;
ALTER USER 'sl_postfix'@'__SL_VM_PRIVATE_IP__'
  REQUIRE SSL
  WITH MAX_USER_CONNECTIONS 10
  PASSWORD EXPIRE NEVER
  ACCOUNT UNLOCK;
-- After the transform creates the tables, run scripts/oci-mysql-postfix-grant.sql.
-- MySQL rejects a table-level SELECT grant before custom_domain exists.

-- Verification (run as administrator):
-- SHOW GRANTS FOR 'sl_app'@'%';
-- SHOW GRANTS FOR 'sl_postfix'@'__SL_VM_PRIVATE_IP__';
-- Negative checks as sl_app: SELECTs against costco/anki/mcp_* must fail.
