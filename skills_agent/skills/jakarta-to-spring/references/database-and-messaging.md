# Database & Messaging Migration

## DataSource Configuration
Jakarta EE / Open Liberty uses server.xml datasources. Spring Boot uses `application.properties`:
```properties
spring.datasource.url=jdbc:derby:memory:testdb;create=true
spring.datasource.driver-class-name=org.apache.derby.jdbc.EmbeddedDriver
spring.datasource.username=app
spring.datasource.password=
```

## Critical: JDBC Drivers Are NOT Bundled
Open Liberty bundles Derby and DB2 JDBC drivers. Spring Boot does NOT.
You must add the driver as an explicit dependency:
```xml
<!-- For Derby (in-memory) -->
<dependency>
  <groupId>org.apache.derby</groupId>
  <artifactId>derby</artifactId>
  <scope>runtime</scope>
</dependency>

<!-- For PostgreSQL -->
<dependency>
  <groupId>org.postgresql</groupId>
  <artifactId>postgresql</artifactId>
  <scope>runtime</scope>
</dependency>
```
Without the driver dependency: `ClassNotFoundException: org.apache.derby.jdbc.EmbeddedDriver`

## JPA / Hibernate
- Open Liberty JPA config → Spring Boot JPA auto-configuration
- `persistence.xml` → Remove (Spring Boot auto-configures from `application.properties`)
- `spring.jpa.hibernate.ddl-auto=create-drop` for testing (equivalent to Liberty's `createDatabase=true`)
- `spring.jpa.show-sql=true` for debugging
- Add `spring-boot-starter-data-jpa` dependency

## Schema Initialization
If the Jakarta app used `import.sql` or Liberty's `server.xml` for initial data:
- Spring Boot supports `spring.sql.init.mode=always` + `schema.sql` / `data.sql` in `resources/`
- OR use Flyway/Liquibase with `spring-boot-starter-flyway`

## Multi-Schema Databases
If the Jakarta app used multiple schemas:
- Add `spring.jpa.properties.hibernate.default_schema=SCHEMA_NAME`
- OR set schema per entity with `@Table(schema = "SCHEMA_NAME")`

## Bean Validation
- Jakarta EE includes Bean Validation automatically
- Spring Boot requires `spring-boot-starter-validation` as an explicit dependency
- Without it: `NoProviderFoundException: Unable to create a Configuration`
