# Configuration Mapping

Translate OpenLiberty/Jakarta/MicroProfile keys to Quarkus while preserving runtime behavior.

## Server

- OpenLiberty `httpEndpoint` port -> `quarkus.http.port`
- OpenLiberty context-root settings -> `quarkus.http.root-path`

## Datasource and JPA

- OpenLiberty datasource JDBC URL -> `quarkus.datasource.jdbc.url`
- OpenLiberty datasource user -> `quarkus.datasource.username`
- OpenLiberty datasource password -> `quarkus.datasource.password`
- JPA schema generation settings -> `quarkus.hibernate-orm.database.generation`
- SQL logging settings -> `quarkus.hibernate-orm.log.sql`
- If the source project uses an `import.sql` or seed data script to populate initial database rows, ensure it is at `src/main/resources/import.sql`. Quarkus loads `import.sql` by default when `database.generation=drop-and-create`; if not picked up, set `quarkus.hibernate-orm.sql-load-script=import.sql` explicitly.

## Logging

- OpenLiberty package trace/log levels -> `quarkus.log.category."<package>".level`

## Profiles and Environment

- OpenLiberty environment-specific server configs -> Quarkus `%dev/%test/%prod` profile properties
- `microprofile-config.properties` keys -> Quarkus/MicroProfile property equivalents

## Notes

- Consolidate runtime-relevant app settings into `application.properties` when possible.
- Keep secrets externalized.
