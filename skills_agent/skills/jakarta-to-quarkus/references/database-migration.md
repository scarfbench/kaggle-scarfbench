# Database Migration: Open Liberty → Quarkus

## DataSource Configuration
Open Liberty uses `server.xml` datasources. Quarkus uses `application.properties`:
```properties
# For Derby (in-memory)
quarkus.datasource.db-kind=derby
quarkus.datasource.jdbc.url=jdbc:derby:memory:testdb;create=true
quarkus.datasource.username=app
quarkus.datasource.password=
```

## Critical: JDBC Driver Extensions Are Required
Open Liberty bundles Derby and DB2 JDBC drivers. Quarkus does NOT.
You MUST add the JDBC driver as a Quarkus extension:
```xml
<!-- For Derby (in-memory) -->
<dependency>
  <groupId>io.quarkus</groupId>
  <artifactId>quarkus-jdbc-derby</artifactId>
</dependency>

<!-- For PostgreSQL -->
<dependency>
  <groupId>io.quarkus</groupId>
  <artifactId>quarkus-jdbc-postgresql</artifactId>
</dependency>
```
Without the driver extension: `Driver does not support the provided URL`

## Critical: Derby URL Format
Open Liberty accepts `jdbc:derby:rsvp;create=true`. Quarkus Agroal requires
`jdbc:derby:memory:rsvp;create=true` (the `memory:` sub-protocol is required
for in-memory databases). Without it: `Driver does not support the provided URL`

## Required Extensions for JPA
```xml
<dependency>
  <groupId>io.quarkus</groupId>
  <artifactId>quarkus-hibernate-orm</artifactId>
</dependency>
<dependency>
  <groupId>io.quarkus</groupId>
  <artifactId>quarkus-agroal</artifactId>
</dependency>
```

## Remove
- `persistence.xml` → Quarkus auto-configures from `application.properties`
- `server.xml` datasource definitions → Replace with `quarkus.datasource.*` properties
- Open Liberty JDBC driver references → Replace with Quarkus JDBC extensions

## Schema Initialization
If the Jakarta app used `import.sql`:
- Quarkus supports `import.sql` in `src/main/resources/` automatically with Hibernate ORM
- Or use `quarkus.hibernate-orm.database.generation=drop-and-create` for dev mode

## PostgreSQL Credentials
For apps using PostgreSQL (e.g., realworld), the datasource credentials MUST match
the test container's PostgreSQL instance. Check the Dockerfile CMD for the PostgreSQL
user/database setup and configure `application.properties` accordingly.
