-- Substitute the private source IPv4 address of VM-alpha for __SL_VM_PRIVATE_IP__.
-- Run as the managed instance administrator after the MySQL migration.
GRANT SELECT ON simplelogin.custom_domain TO 'sl_postfix'@'__SL_VM_PRIVATE_IP__';
SHOW GRANTS FOR 'sl_postfix'@'__SL_VM_PRIVATE_IP__';
