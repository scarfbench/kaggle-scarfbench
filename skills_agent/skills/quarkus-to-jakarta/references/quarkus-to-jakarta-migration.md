# Quarkus → Jakarta EE Migration

## Project Structure
- Quarkus uses `src/main/resources/application.properties` for config
- Jakarta EE uses `src/main/liberty/config/server.xml` for server config
- Create the `src/main/liberty/config/` directory structure

## CDI Annotations (mostly the same)
- Quarkus CDI → Jakarta CDI — most annotations are identical
- `@ApplicationScoped`, `@RequestScoped`, `@SessionScoped` → same
- `@Inject` → same
- `@Produces` → same

## REST / JAX-RS
- Quarkus RESTEasy → Jakarta REST (same JAX-RS API)
- `@Path`, `@GET`, `@POST`, `@PUT`, `@DELETE` → same
- `@Produces`, `@Consumes` → same
- Add `restfulWS-3.1` to server.xml

## Configuration
- Quarkus `application.properties` → Jakarta EE config varies:
  - `quarkus.datasource.*` → Define datasource in server.xml
  - `quarkus.http.port` → `<httpEndpoint httpPort="9080"/>` in server.xml
  - Custom properties → Use MicroProfile Config: `@ConfigProperty` in `META-INF/microprofile-config.properties`

## Dependency Changes
- Remove ALL `io.quarkus:*` dependencies
- Remove `quarkus-maven-plugin`
- Add `liberty-maven-plugin`
- Add Jakarta EE API dependencies with `provided` scope:
  ```xml
  <dependency>
      <groupId>jakarta.platform</groupId>
      <artifactId>jakarta.jakartaee-api</artifactId>
      <version>10.0.0</version>
      <scope>provided</scope>
  </dependency>
  ```
  Or use individual Jakarta APIs as needed.

## Scheduler
- Quarkus `@Scheduled` → Jakarta `@Scheduled` (different package)
  - `io.quarkus.scheduler.Scheduled` → `jakarta.enterprise.concurrent.Schedule` or use EJB `@Schedule`
  - Requires `enterpriseBeansLite-4.0` feature for EJB timers

## WebSocket
- Quarkus WebSocket → Jakarta WebSocket (same JSR 356 API)
- `@ServerEndpoint` → same, requires `websocket-2.1` feature

## Messaging
- Quarkus SmallRye → Jakarta Messaging (JMS)
- `@Incoming`/`@Outgoing` → `@MessageDriven` + JMS
- Requires `messaging-3.1` feature

## Multi-Module Projects
- Quarkus multi-module → Jakarta multi-module
- Preserve the reactor structure
- The `liberty-maven-plugin` goes in the WAR module (the web module)
- Dockerfile `mvn liberty:run` runs from the WAR module directory
