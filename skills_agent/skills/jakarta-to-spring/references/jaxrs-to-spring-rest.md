# JAX-RS → Spring REST Migration

## Annotation Mapping
| JAX-RS | Spring REST |
|--------|-------------|
| `@Path("/api")` on class | `@RequestMapping("/api")` on class |
| `@GET` | `@GetMapping` |
| `@POST` | `@PostMapping` |
| `@PUT` | `@PutMapping` |
| `@DELETE` | `@DeleteMapping` |
| `@Path("/users/{id}")` | `@GetMapping("/users/{id}")` |
| `@PathParam("id")` | `@PathVariable("id")` |
| `@QueryParam("name")` | `@RequestParam("name")` |
| `@FormParam("name")` | `@RequestParam("name")` |
| `@HeaderParam("auth")` | `@RequestHeader("auth")` |
| `@Context UriInfo` | `@RequestParam` / `@PathVariable` (extract what you need) |
| `@Produces("application/json")` | `produces = "application/json"` on `@RequestMapping` |
| `@Consumes("application/json")` | `consumes = "application/json"` on `@RequestMapping` |
| `Response.ok(entity).build()` | `ResponseEntity.ok(entity)` |
| `Response.status(404).build()` | `ResponseEntity.notFound().build()` |

## Critical: Path Prefix
- JAX-RS `@ApplicationPath("/api")` → Spring `server.servlet.context-path=/api` in `application.properties`
  OR add the prefix to every `@RequestMapping`
- If smoke tests expect `/webapi/status`, the controller MUST serve at `/webapi/status`

## Critical: Content Negotiation
JAX-RS `@Produces` maps to Spring's `produces` attribute. If the original app served
both JSON and XML:
```java
// JAX-RS
@GET @Path("/customers") @Produces({"application/json", "application/xml"})

// Spring REST
@GetMapping(value = "/customers", produces = {"application/json", "application/xml"})
```

## Error Messages Must Match Exactly
If the Jakarta app returned "Missing required parameter: name" for missing input,
the Spring controller MUST return the exact same string. Playwright tests assert
exact text content.

## SOAP / JAX-WS (No Direct Equivalent)
Spring Boot has no built-in SOAP support. Options:
1. **Apache CXF with Spring**: Drop-in JAX-WS support
   ```xml
   <dependency>
     <groupId>org.apache.cxf</groupId>
     <artifactId>cxf-spring-boot-starter-jaxws</artifactId>
     <version>4.x</version>
   </dependency>
   ```
2. **Spring Web Services** (`spring-ws`): Contract-first, WSDL-based
3. **Rewrite as REST**: If the SOAP API is simple, convert to REST endpoints

For `helloservice`-type tasks that use JAX-WS:
- Add `cxf-spring-boot-starter-jaxws` dependency
- Annotate the service with `@WebService` + `@SOAPBinding`
- Configure CXF endpoint in a `@Configuration` class
- Ensure WSDL is accessible at the expected path (default: `/services/`)

## Content Type Headers
Spring REST defaults differ from JAX-RS:
- Always specify `produces` in `@GetMapping` if the test expects a specific content type
- For plain text responses: `@GetMapping(value = "/greeting", produces = "text/plain")`
- For XML responses: `@GetMapping(value = "/data", produces = "application/xml")`
