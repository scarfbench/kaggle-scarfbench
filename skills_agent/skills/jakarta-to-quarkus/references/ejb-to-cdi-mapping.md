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
- `@PostConstruct` works the same in CDI, BUT `@Transactional` is NOT active during
  `@PostConstruct` on `@ApplicationScoped` beans in Quarkus
  - For data seeding, use `void init(@Observes StartupEvent ev)` with `@Transactional` instead
- `@PreDestroy` → same in CDI

## Timers
- `@Schedule` / `@Schedules` → `io.quarkus.scheduler.Scheduled` (NOT `jakarta.enterprise.concurrent`)
- `@Timeout` + `TimerService` → `io.quarkus.scheduler.Scheduled` with cron/duration expressions
- `@Singleton` + `@Startup` + `@Schedule` → `@ApplicationScoped` + `@Scheduled`

## Asynchronous
- `@Asynchronous` → `@Async` is NOT available in Quarkus CDI. Use `CompletableFuture` directly
  or SmallRye Reactive Messaging for async processing.

## Interceptors
- `@Interceptor` + `@AroundInvoke` → same API in `jakarta.interceptor`, but must also
  define an `@InterceptorBinding` annotation and register the interceptor in `beans.xml`
  or via `@Priority`
- `@Interceptors({...})` → `@InterceptorBinding` on the target + `@Priority` on the interceptor

## Important
- Quarkus JAX-RS resources are effectively singletons. Do NOT inject `@SessionScoped` beans
  directly into JAX-RS resource classes — use `@RequestScoped` or `@ApplicationScoped` instead.
