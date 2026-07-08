# Code Mapping

Use these mappings as defaults; adapt to project architecture.

## Injection and Scopes

- `@Inject` -> `@Autowired` (constructor injection preferred)
- `@ApplicationScoped` -> `@Service` / `@Component` / `@Repository` as appropriate
- CDI producers -> Spring `@Configuration` + `@Bean`

### CDI Qualifier Migration

CDI `@Qualifier` annotations and `@Produces` methods must be migrated together. The most common failure mode is a mismatch between the qualifier mechanism on the bean definition side vs. the injection point side.

**Pattern**: When a CDI app uses custom qualifier annotations (e.g. `@High`, `@Low`, `@Credit`, `@Debit`, `@Random`), convert them to Spring custom `@Qualifier` meta-annotations:

```java
// CDI custom qualifier -> Spring custom qualifier
@Qualifier @Retention(RUNTIME) @Target({TYPE, METHOD, FIELD, PARAMETER})
@interface High {}

// Bean definition side
@Bean @High
public Executor highExecutor() { ... }

// Injection point side - MUST use the same custom annotation, NOT @Qualifier("high")
public JobService(@High Executor highPrioExecutor, ...) { ... }
```

**Common mistake**: Using `@Qualifier("high")` (string-based) at the injection point while the bean is qualified with the custom `@High` annotation type. Spring treats these as different qualifier mechanisms and will report "No qualifying bean of type ... found" even though candidates exist. The error message will explicitly say candidates were found but could not be injected.

**Rule**: Whatever qualifier mechanism is used on the `@Bean` method (custom annotation or `@Qualifier("name")`), the same mechanism must be used at the injection point. Mixing the two does not work in Spring.

**Applies to**: All CDI producer methods that use custom `@Qualifier` annotations, `@Named` as a qualifier, or any non-default qualifier. Common in apps with multiple beans of the same type (e.g., multiple `Executor`, `ObjectMapper`, `DataSource` beans).

## Web Endpoints

- `@Path` -> `@RequestMapping`
- `@GET` -> `@GetMapping`
- `@POST` -> `@PostMapping`
- `@PUT` -> `@PutMapping`
- `@DELETE` -> `@DeleteMapping`
- `@PathParam` -> `@PathVariable`
- `@QueryParam` -> `@RequestParam`

## Transactions and Validation

- `jakarta.transaction.Transactional` -> `org.springframework.transaction.annotation.Transactional`
- `jakarta.validation.Valid` -> `jakarta.validation.Valid` (typically unchanged)

## Security and Context

- Jakarta Security/OpenLiberty auth integrations -> Spring Security config and filters.

## Bootstrapping

- Add `@SpringBootApplication` main entrypoint if absent.
- Replace container-driven bootstrap assumptions with Spring Boot application lifecycle.
