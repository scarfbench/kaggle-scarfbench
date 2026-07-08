## JSF/Facelets → Spring Boot Migration

### The Problem
Quarkus supports Jakarta Faces (JSF) via the `quarkus-faces` extension. Spring Boot
has NO built-in JSF support. If the Quarkus app uses `.xhtml` Facelets pages, you
have two options:

### Option A: JoinFaces (Recommended for complex JSF apps)
Add the JoinFaces starter to use JSF in Spring Boot:
```xml
<dependency>
  <groupId>org.joinfaces</groupId>
  <artifactId>joinfaces-starter</artifactId>
  <version>5.x</version>
</dependency>
```
This brings in Mojarra + PrimeFaces integration. Configure in `application.yml`:
```yaml
joinfaces:
  faces-servlet:
    url-patterns: *.xhtml
```

### Option B: Rewrite to Spring MVC + Thymeleaf
For simpler apps, convert JSF views to Thymeleaf templates:
- `.xhtml` → `.html` in `src/main/resources/templates/`
- `#{bean.property}` → `th:text="${bean.property}"`
- `<h:form>` → `<form th:action="@{/endpoint}">`
- `<h:inputText>` → `<input type="text" th:field="*{field}">`
- `<h:commandButton>` → `<button type="submit">`
- `@Named` / `@ViewScoped` beans → `@Controller` + `@RequestMapping` or `@RestController`

### Critical: Preserve HTML Structure
Smoke tests check for EXACT element labels, form structure, and text.
When rewriting JSF→Thymeleaf, you must produce identical HTML output:
- Same form field names and IDs
- Same button labels ("Set Timer", "Send", etc.)
- Same error messages (exact text, not paraphrased)
- Same page structure and element hierarchy

### HTTP Error Pages
Spring Boot shows a "Whitelabel Error Page" for 404s by default. If the Quarkus
app served custom error pages, you must replicate them exactly. Alternatively,
add `server.error.whitelabel.enabled=false` and provide your own error template.
