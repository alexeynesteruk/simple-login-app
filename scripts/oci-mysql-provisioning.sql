-- OCI MySQL HeatWave provisioning for SimpleLogin (run as the managed
-- instance administrator; passwords are supplied by the operator and must
-- never be committed).
--
-- Prerequisites that cannot be expressed in SQL:
--   * Add an NSG/security-list ingress rule allowing TCP 3306 from the
--     rescue-instance VNIC (the host presents as 10.0.1.213 after NAT) to
--     the MySQL private endpoint only.
--   * Confirm the endpoint accepts TLS and obtain its CA bundle for
--     PyMySQL ssl_ca + ssl_check_hostname on the application and tls_CAfile + tls_verify_cert on Postfix.

CREATE DATABASE IF NOT EXISTS simplelogin
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;

CREATE USER IF NOT EXISTS 'sl_app'@'%' IDENTIFIED BY '__SL_APP_PASSWORD__';
ALTER USER 'sl_app'@'%'
  WITH MAX_USER_CONNECTIONS 60
  PASSWORD EXPIRE NEVER
  ACCOUNT UNLOCK;
GRANT ALL PRIVILEGES ON simplelogin.* TO 'sl_app'@'%';

CREATE USER IF NOT EXISTS 'sl_postfix'@'%' IDENTIFIED BY '__SL_POSTFIX_PASSWORD__';
ALTER USER 'sl_postfix'@'%'
  WITH MAX_USER_CONNECTIONS 10
  PASSWORD EXPIRE NEVER
  ACCOUNT UNLOCK;
GRANT SELECT ON simplelogin.custom_domain TO 'sl_postfix'@'%';

FLUSH PRIVILEGES;

-- Verification (run as administrator):
-- SHOW GRANTS FOR 'sl_app'@'%';
-- SHOW GRANTS FOR 'sl_postfix'@'%';
-- Negative checks as sl_app: SELECTs against costco/anki/mcp_* must fail.
