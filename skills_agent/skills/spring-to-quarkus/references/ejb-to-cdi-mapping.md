# EJB → CDI Migration (for Quarkus)

## Bean Types
- `@Stateless` → `@ApplicationScoped` (or `@RequestScoped` for per-request beans)
- `@Stateful` → `@SessionScoped` or `@ConversationScoped`
- `@Singleton` → `@ApplicationScoped`
- `@MessageDriven` → `@ApplicationScoped` + SmallRye Reactive Messaging

## Named Bean Lookups
- `@Stateless(name="FullEJB3")` → `@Named("FullEJB3") @ApplicationScoped`
- `InitialContext.lookup("java:comp/env/...")` → `@Inject` the bean directly
- If code looks up beans by name at runtime, add `@Named("...")` to the CDI bean

## Lifecycle
- `@PostConstruct` works the same in CDI, BUT `@Transactional` is NOT active during `@PostConstruct` on `@ApplicationScoped` beans in Quarkus
  - For data seeding, use `void init(@Observes StartupEvent ev)` with `@Transactional` instead
- `@PreDestroy` → same in CDI

## Timers
- `@Schedule` / `@Schedules` → `io.quarkus.scheduler.Scheduled` (NOT `jakarta.enterprise.concurrent`)
- `@Timeout` + `TimerService` → `io.quarkus.scheduler.Scheduled` with cron/duration expressions

## Interceptors
- `@Interceptor` + `@AroundInvoke` → same API in `jakarta.interceptor`, but must also define an `@InterceptorBinding` annotation and register the interceptor in `beans.xml` or via `@Priority`
- `@Interceptors({...})` → `@InterceptorBinding` on the target + `@Priority` on the interceptor class

## CDI Qualifier Migration
CDI `@Qualifier` annotations and `@Produces` methods must be migrated together. The most common failure mode is a mismatch between the qualifier mechanism on the bean definition side vs. the injection point side.

When a CDI app uses custom qualifier annotations (e.g. `@High`, `@Low`, `@Credit`, `@Debit`, `@Random`), convert them to Spring custom `@Qualifier` meta-annotations:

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

- **Common mistake**: Using `@Qualifier("high")` (string-based) at the injection point while the bean is qualified with the custom `@High` annotation type. Spring treats these as different qualifier mechanisms and will report "No qualifying bean of type ... found" even though candidates exist. The error message will explicitly say candidates were found but could not be injected.
- **Rule**: Whatever qualifier mechanism is used on the `@Bean` method (custom annotation or `@Qualifier("name")`), the same mechanism must be used at the injection point. Mixing the two does not work in Spring.
- **Applies to**: All CDI producer methods that use custom `@Qualifier` annotations, `@Named` as a qualifier, or any non-default qualifier. Common in apps with multiple beans of the same type (e.g., multiple `Executor`, `ObjectMapper`, `DataSource` beans).

## Important
- Quarkus JAX-RS resources are effectively singletons. Do NOT inject `@SessionScoped` beans directly into JAX-RS resource classes — use `@RequestScoped` or `@ApplicationScoped` instead, or access session state via `@Context HttpServletRequest`.
