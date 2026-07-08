# Spring Boot → Jakarta EE Migration

## Project Structure Overhaul
Spring Boot and Jakarta EE have fundamentally different project structures:

**Spring Boot:**
```
src/main/java/
src/main/resources/
  application.properties
  static/
  templates/
```

**Jakarta EE (Open Liberty):**
```
src/main/java/
src/main/liberty/
  config/
    server.xml
src/main/webapp/
  WEB-INF/
    web.xml (optional)
    beans.xml (required for CDI)
```

## Critical: Create server.xml
You MUST create `src/main/liberty/config/server.xml`. This is the equivalent of
Spring Boot's `application.properties` + auto-configuration. Without it, Liberty
has no features enabled and the server won't start.

## Critical: Create beans.xml
You MUST create `src/main/webapp/WEB-INF/beans.xml` for CDI to work:
```xml
<?xml version="1.0" encoding="UTF-8"?>
<beans xmlns="https://jakarta.ee/xml/ns/jakartaee"
       xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
       xsi:schemaLocation="https://jakarta.ee/xml/ns/jakartaee
       https://jakarta.ee/xml/ns/jakartaee/beans_4_0.xsd"
       version="4.0" bean-discovery-mode="annotated">
</beans>
```

## Spring MVC → JAX-RS
| Spring | Jakarta EE |
|--------|-----------|
| `@RestController` | `@Path("")` + `@ApplicationPath` class |
| `@GetMapping("/path")` | `@GET` + `@Path("/path")` |
| `@PostMapping("/path")` | `@POST` + `@Path("/path")` |
| `@RequestParam("name")` | `@QueryParam("name")` or `@FormParam("name")` |
| `@PathVariable("id")` | `@PathParam("id")` |
| `@RequestBody` | Method parameter (auto-deserialized) |
| `ResponseEntity.ok(body)` | `Response.ok(body).build()` |
| `@RequestMapping` | `@Path` + `@GET`/`@POST` etc. |

## Spring DI → CDI
| Spring | Jakarta EE |
|--------|-----------|
| `@Component` | `@ApplicationScoped` |
| `@Service` | `@ApplicationScoped` |
| `@Repository` | `@ApplicationScoped` |
| `@Autowired` | `@Inject` |
| `@Qualifier("name")` | `@Named("name")` |
| `@Value("${prop}")` | `@ConfigProperty(name = "prop")` (MicroProfile) |
| `@Configuration` + `@Bean` | `@Produces` method |
| `@Scope("prototype")` | `@Dependent` |

## Spring Data JPA → Jakarta Persistence
- `@Entity`, `@Id`, `@OneToMany` etc. → same (Jakarta Persistence API)
- `CrudRepository` / `JpaRepository` → Create a `@ApplicationScoped` DAO class with `EntityManager`:
  ```java
  @ApplicationScoped
  public class CustomerDao {
      @Inject
      private EntityManager em;

      public Customer findById(Long id) {
          return em.find(Customer.class, id);
      }
  }
  ```
- `application.properties` datasource → `server.xml` datasource:
  ```xml
  <dataSource id="DefaultDataSource" jndiName="jdbc/default">
      <jdbcDriver libraryRef="DerbyLib"/>
      <properties.derby.embedded databaseName="memory:testdb" createDatabase="create"/>
  </dataSource>
  <library id="DerbyLib">
      <file name="${shared.resource.dir}/derby.jar"/>
  </library>
  ```

## Thymeleaf → JSP or Facelets
- Spring Boot + Thymeleaf → Jakarta EE + JSP (using `pages-3.1` feature) or JSF (using `faces-4.0` feature)
- Move templates from `src/main/resources/templates/` to `src/main/webapp/`
- `th:text="${var}"` → `${var}` (JSP EL) or `#{bean.property}` (JSF EL)
- `th:each="item : ${list}"` → `<c:forEach items="${list}" var="item">` (JSTL)

## Spring Boot Test → Jakarta EE Test
- Remove `@SpringBootTest`, `@WebMvcTest`, `@DataJpaTest`
- Remove `@ActiveProfiles`, `@TestPropertySource`
- Use Arquillian or Liberty Maven Plugin integration tests instead
- Do NOT leave Spring test imports in the codebase — they won't compile

## Packaging
- Spring Boot uses JAR packaging with embedded Tomcat
- Jakarta EE uses WAR packaging deployed to Open Liberty
- Change `<packaging>jar</packaging>` to `<packaging>war</packaging>`
- Add `liberty-maven-plugin` (NOT `spring-boot-maven-plugin`)
- Remove `spring-boot-starter-*` dependencies
- Add Jakarta EE API with `provided` scope
