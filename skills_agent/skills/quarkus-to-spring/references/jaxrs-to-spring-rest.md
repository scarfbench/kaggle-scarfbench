## JAX-RS → Spring REST Migration

### Annotation Mapping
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

### Critical: Path Prefix
- JAX-RS `@ApplicationPath("/api")` → Spring `server.servlet.context-path=/api` in `application.properties`
  OR add the prefix to every `@RequestMapping`
- If smoke tests expect `/greeting?name=Alice`, the controller MUST serve at `/greeting`

### Error Messages Must Match Exactly
If the Quarkus app returned "Missing required parameter: name" for missing input,
the Spring controller MUST return the exact same string. Smoke tests assert
exact text content. Even small differences cause test failures:
- WRONG: `"Error: 'name' parameter is required"`
- RIGHT: `"Missing required parameter: name"`

### SOAP / JAX-WS (No Direct Equivalent)
Spring Boot has no built-in SOAP support. Options:
1. **Spring Web Services** (`spring-ws`): Contract-first, WSDL-based
2. **Apache CXF with Spring**: Drop-in JAX-WS support
3. **Rewrite as REST**: If the SOAP API is simple, convert to REST endpoints

For `helloservice`-type tasks that use JAX-WS:
- Add `org.apache.cxf:spring-boot-starter-cxf` dependency
- Annotate the service with `@WebService` + `@SOAPBinding`
- Configure CXF endpoint in a `@Configuration` class
- Ensure WSDL is accessible at the expected path

### Content Type Headers
Spring REST defaults differ from JAX-RS:
- Always specify `produces` in `@GetMapping` if the test expects a specific content type
- For plain text responses: `@GetMapping(value = "/greeting", produces = "text/plain")`
- For XML responses: `@GetMapping(value = "/data", produces = "application/xml")`
