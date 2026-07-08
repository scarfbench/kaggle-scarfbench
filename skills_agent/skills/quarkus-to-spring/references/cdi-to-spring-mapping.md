## CDI / EJB → Spring DI Migration

### Bean Definitions
- `@ApplicationScoped` → `@Component` or `@Service` or `@Repository`
- `@RequestScoped` → `@Scope("request")` or `@RequestScope`
- `@SessionScoped` → `@Scope("session")` or `@SessionScope` (rare in REST APIs)
- `@Dependent` → `@Component` (default Spring scope is singleton)
- `@Singleton` → `@Component` (Spring singletons are the default)

### Producer Methods → @Configuration + @Bean
CDI `@Produces` methods MUST become Spring `@Bean` methods on a `@Configuration` class:

WRONG:
```java
@Component  // Cannot have @Component AND @Bean for same type
public class MyProducer {
    @Bean
    public EntityManager entityManager() { ... }
}
```

RIGHT:
```java
@Configuration  // Dedicated config class, no @Component
public class MyConfig {
    @Bean
    public EntityManager entityManager() { ... }
}
```

**Critical**: A class annotated `@Configuration` should NOT also be annotated `@Component`.
If both are present, Spring registers the bean twice, causing `BeanDefinitionOverrideException`.

### Injection
- `@Inject` → `@Autowired` (or constructor injection, which is preferred)
- `@Named("beanName")` → `@Qualifier("beanName")`
- `Instance<T>` → `@Autowired List<T>` or `ObjectProvider<T>`

### Asynchronous
- EJB `@Asynchronous` → Spring `@Async` + `@EnableAsync` on `@Configuration` class
- Must return `CompletableFuture<T>` or `Future<T>`

### Timers
- EJB `@Schedule` / `@Schedules` → Spring `@Scheduled` + `@EnableScheduling`
- EJB `@Timeout` + `TimerService` → Spring `@Scheduled(fixedRate=...)` or `@Scheduled(cron="...")`
- EJB `@Singleton` + `@Startup` + `@Schedule` → Spring `@Component` + `@Scheduled`

### Transactions
- `@Transactional` (Jakarta) → `@Transactional` (Spring)
  - Same annotation name, DIFFERENT package: `org.springframework.transaction.annotation.Transactional`
  - Spring's `@Transactional` has different default propagation than Jakarta's

### Bean Validation
- `jakarta.validation` annotations work in Spring Boot if `spring-boot-starter-validation` is added
- Without it: `NoProviderFoundException: Unable to create a Configuration, because no Jakarta Bean Validation provider could be found`
- Add: `spring-boot-starter-validation` dependency
