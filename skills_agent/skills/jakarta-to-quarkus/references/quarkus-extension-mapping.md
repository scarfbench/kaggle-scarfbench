# Quarkus Extension Mapping (Jakarta EE → Quarkus)

> **After migration, verify your Quarkus build includes the required extensions.** Run `mvn quarkus:list-extensions` or check the startup log line `Installed features: [...]`. If a framework feature (template engine, websocket, SOAP, JSF, servlet, scheduler) is used in the code but NOT listed in installed features, the app will either fail to start or exit immediately.

## Extension Lookup Table

| When the project uses... | You MUST add this Quarkus extension | NOT this plain dependency |
|---|---|---|
| JPA / `@Entity` | `io.quarkus:quarkus-hibernate-orm` + `io.quarkus:quarkus-agroal` + `io.quarkus:quarkus-jdbc-derby` (or `quarkus-jdbc-postgresql`) | `jakarta.persistence:jakarta.persistence-api` |
| Servlet (`@WebServlet`) | `io.quarkus:quarkus-undertow` | `jakarta.servlet:jakarta.servlet-api` (compile-only OK, but undertow must be runtime) |
| WebSocket `@ServerEndpoint` | `io.quarkus:quarkus-undertow-websockets` (for JSR 356 `getOpenSessions()`) | `jakarta.websocket:jakarta.websocket-api` |
| WebSocket (Vert.x) | `io.quarkus:quarkus-websockets` (limited: no `getOpenSessions()`) | — |
| SOAP / JAX-WS | `io.quarkiverse.cxf:quarkus-cxf` + `quarkus-cxf-rt-frontend-jaxws` | `jakarta.xml.ws:jakarta.xml.ws-api` |
| JSF / Facelets | `io.quarkiverse.faces:quarkus-faces` | `jakarta.faces:jakarta.faces-api` |
| JSON REST | `io.quarkus:quarkus-resteasy-jackson` (or `quarkus-resteasy-jsonb`) | `com.fasterxml.jackson.core:jackson-databind` (conflicts with BOM) |
| Bean Validation | `io.quarkus:quarkus-hibernate-validator` | `jakarta.validation:jakarta.validation-api` |
| Scheduler / Cron | `io.quarkus:quarkus-scheduler` (use `io.quarkus.scheduler.Scheduled`) | `jakarta.enterprise.concurrent` (not available in Quarkus) |
| EJB `@Schedule` / `@Timeout` | `io.quarkus:quarkus-scheduler` + replace with `@Scheduled` | `jakarta.ejb:jakarta.ejb-api` |
| Messaging (JMS) | `io.quarkus:quarkus-smallrye-reactive-messaging` | `jakarta.jms:jakarta.jms-api` |
| File upload | `io.quarkus:quarkus-undertow` (servlet multipart) | Plain servlet API |

## Critical Rules

1. **Never add explicit `com.fasterxml.jackson` dependencies.** Quarkus's `quarkus-resteasy-jackson` extension provides Jackson. Adding your own version causes `ClassNotFoundException` for classes like `RecyclerPool` due to version mismatches.

2. **After migration, verify your Quarkus build includes the required extensions.** Run `mvn quarkus:list-extensions` or check the startup log line `Installed features: [...]`. If a framework feature is used in the code but NOT listed in installed features, the app will fail.

3. **For databases, you MUST add the JDBC driver extension.** Open Liberty bundles Derby and DB2; Quarkus requires `quarkus-jdbc-derby`, `quarkus-jdbc-postgresql`, etc.
