## Database & Messaging Migration

### DataSource Configuration
Quarkus uses `quarkus.datasource.*` properties. Spring Boot uses `spring.datasource.*`:
- `quarkus.datasource.jdbc.url` → `spring.datasource.url`
- `quarkus.datasource.username` → `spring.datasource.username`
- `quarkus.datasource.password` → `spring.datasource.password`
- `quarkus.datasource.db-kind` → `spring.datasource.driver-class-name`

### JPA / Hibernate
- `quarkus.hibernate-orm.*` → `spring.jpa.*`
- `quarkus.hibernate-orm.database.generation=drop-and-create` → `spring.jpa.hibernate.ddl-auto=create-drop`
- `quarkus.hibernate-orm.log.sql=true` → `spring.jpa.show-sql=true`
- Add `spring-boot-starter-data-jpa` dependency

### Schema Initialization
If the Quarkus app used `import.sql` for initial data:
- Spring Boot supports `spring.sql.init.mode=always` + `schema.sql` / `data.sql` in `resources/`
- OR use Flyway/Liquibase with `spring-boot-starter-flyway`

### Multi-Schema Databases
If the Quarkus app used multiple schemas (e.g., `BARISTA`, `KITCHEN`):
- Add `spring.jpa.properties.hibernate.default_schema=COFFEESHOP`
- OR set schema per entity with `@Table(schema = "BARISTA")`
- Ensure the H2/PostgreSQL user has permissions for all schemas

### Bean Validation
- Quarkus includes Hibernate Validator automatically
- Spring Boot requires `spring-boot-starter-validation` as an explicit dependency
- Without it: `NoProviderFoundException: Unable to create a Configuration`

### Reactive Messaging
- Quarkus SmallRye (`@Incoming`/`@Outgoing`) → Spring Integration or Spring Cloud Stream
- `mp.messaging.incoming.*` → Spring `spring.cloud.stream.bindings.*`
- SmallRye `@Channel` → Spring `@Autowired MessageChannel`
