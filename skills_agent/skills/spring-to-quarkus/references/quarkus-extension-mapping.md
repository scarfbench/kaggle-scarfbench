# Quarkus Extension Mapping (Spring → Quarkus)

> **After migration, verify your Quarkus build includes the required extensions.** Run `mvn quarkus:list-extensions` or check the startup log line `Installed features: [...]`. If a framework feature (template engine, websocket, SOAP, JSF, servlet, scheduler) is used in the code but NOT listed in installed features, the app will either fail to start or exit immediately.

## Extension Lookup Table

| When the project uses... | You MUST add this Quarkus extension | NOT this plain dependency |
|---|---|---|
| Thymeleaf templates | `io.quarkiverse.thymeleaf:quarkus-thymeleaf` | `org.thymeleaf:thymeleaf` |
| WebSocket server endpoints | `io.quarkus:quarkus-undertow-websockets` (for JSR 356 `@ServerEndpoint` with `getOpenSessions()`) | `jakarta.websocket:jakarta.websocket-api` |
| WebSocket (Vert.x style) | `io.quarkus:quarkus-websockets` (limited: no `getOpenSessions()`) | — |
| SOAP / JAX-WS | `io.quarkiverse.cxf:quarkus-cxf` + `quarkus-cxf-rt-frontend-jaxws` | `jakarta.xml.ws:jakarta.xml.ws-api` |
| JSF / Facelets / PrimeFaces | `io.quarkiverse.faces:quarkus-faces` or JoinFaces integration | `jakarta.faces:jakarta.faces-api` |
| Servlets (`@WebServlet`) | `io.quarkus:quarkus-undertow` | `jakarta.servlet:jakarta.servlet-api` (compile-only is fine, but undertow must be present at runtime) |
| Messaging (Kafka, AMQP) | `io.quarkus:quarkus-smallrye-reactive-messaging-kafka` etc. | Plain SmallRye artifacts |
| Scheduler / Cron | `io.quarkus:quarkus-scheduler` (use `io.quarkus.scheduler.Scheduled`) | `jakarta.enterprise.concurrent` (not available in Quarkus) |
| EJB `@Schedule` / `@Timeout` | `io.quarkus:quarkus-scheduler` + replace with `@Scheduled` | `jakarta.ejb:jakarta.ejb-api` |
