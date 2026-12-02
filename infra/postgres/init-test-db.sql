SELECT 'CREATE DATABASE getswydd_test'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'getswydd_test')\gexec
