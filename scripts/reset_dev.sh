#!/bin/sh
# Recreate the local dev database (requires a local superuser on PGPORT 5433 as in docs/DEVELOPMENT.md)
set -e
psql -h /tmp -p 5433 -U postgres -q -c "drop database if exists praxis_dev" -c "create database praxis_dev owner praxis_owner" postgres
psql -h /tmp -p 5433 -U postgres -q -d praxis_dev -c "create extension if not exists vector"
