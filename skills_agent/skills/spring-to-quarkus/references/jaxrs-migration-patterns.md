# Servlet → JAX-RS Migration Gotchas

## HttpServletRequest is NOT available in JAX-RS
- `@Context HttpServletRequest` → does NOT work in Quarkus RESTEasy
- Use these instead:
  - URI info: `@Context UriInfo`
  - Headers: `@Context HttpHeaders` or `@HeaderParam`
  - Query params: `@QueryParam`
  - Form params: `@FormParam`
  - Cookies: `@CookieParam`
  - Security: `@Context SecurityContext`

## Always declare @Consumes and @Produces
- Spring MVC infers content types; JAX-RS does not
- `@Consumes("application/json")` on POST/PUT methods
- `@Produces("application/json")` on methods returning JSON
- Missing `@Consumes` causes HTTP 415 (Unsupported Media Type)

## Context Path in HTML output
- If the original servlet rendered text like "Servlet FooServlet at /context-path" in its HTML, the JAX-RS replacement MUST include the same text
- Use `@Context UriInfo` to get the base URI, or hardcode the context path from `quarkus.http.root-path`

## Static Resources
- Quarkus serves static files from `META-INF/resources/` (NOT `resources/static/` or `src/main/webapp/`)
- Move HTML, CSS, JS files to `src/main/resources/META-INF/resources/`

## @SessionScoped in JAX-RS
- JAX-RS resource classes are effectively singletons in Quarkus
- Injecting `@SessionScoped` beans into a JAX-RS resource fails because CDI can't proxy them
- Use `@RequestScoped` instead, or store session state differently
