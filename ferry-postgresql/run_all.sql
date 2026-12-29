-- psql only:  psql -d your_database -f run_all.sql
\set ON_ERROR_STOP on
\ir 01_schema.sql
\ir 02_data.sql
\ir 03_views.sql
\ir 04_queries.sql
\ir 05_transaction.sql
