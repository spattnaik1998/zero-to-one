CREATE TABLE dbo.schema_migrations (
    version int NOT NULL PRIMARY KEY CHECK (version > 0),
    filename nvarchar(255) NOT NULL UNIQUE,
    checksum_sha256 char(64) NOT NULL,
    applied_utc datetime2(3) NOT NULL DEFAULT SYSUTCDATETIME(),
    applied_by sysname NOT NULL DEFAULT ORIGINAL_LOGIN()
);
CREATE ROLE research_loader AUTHORIZATION dbo;
CREATE ROLE research_builder AUTHORIZATION dbo;
GRANT SELECT ON OBJECT::dbo.schema_migrations TO research_loader, research_builder;
