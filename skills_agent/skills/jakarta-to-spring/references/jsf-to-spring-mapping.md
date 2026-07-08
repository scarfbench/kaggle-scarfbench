# JSF/Facelets → Spring Boot Migration

## The Problem
Jakarta EE supports Jakarta Faces (JSF) natively. Spring Boot has NO built-in
JSF support. If the Jakarta app uses `.xhtml` Facelets pages, you must choose
a migration strategy.

## Option A: JoinFaces (Recommended for complex JSF apps)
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

## Option B: Rewrite to Spring MVC + Thymeleaf
For simpler apps, convert JSF views to Thymeleaf templates:
- `.xhtml` → `.html` in `src/main/resources/templates/`
- `#{bean.property}` → `th:text="${bean.property}"`
- `<h:form>` → `<form th:action="@{/endpoint}">`
- `<h:inputText>` → `<input type="text" th:field="*{field}">`
- `<h:commandButton>` → `<button type="submit">`
- `<h:dataTable>` → `th:each` loop
- `<h:outputText>` → `th:text`
- `<h:selectOneMenu>` → `<select th:field="*{field}"><option ...>`
- `<h:messages>` → `th:if="${#fields.hasErrors()}"` + `th:errors`
- `@Named` / `@ViewScoped` beans → `@Controller` + `@RequestMapping`

## Critical: Preserve HTML Structure
Playwright smoke tests check for EXACT element labels, form structure, and text.
When rewriting JSF→Thymeleaf, you must produce identical HTML output:
- Same form field names and IDs
- Same button labels ("Set Timer", "Send", etc.)
- Same error messages (exact text, not paraphrased)
- Same page structure and element hierarchy

## CDI Beans → Spring Controllers
- `@Named("beanName")` + `@ViewScoped` → `@Controller` + `@RequestMapping`
- `@Named` + `@RequestScoped` → `@Controller` + `@RequestMapping`
- `@Named` + `@SessionScoped` → `@Controller` + `@SessionAttributes`
- JSF action methods (`public String action()`) → Spring `@PostMapping` returning view name or redirect

## Navigation Rules
JSF `faces-config.xml` navigation rules → Spring `redirect:` return values from controller methods:
- `<navigation-case><from-outcome>success</from-outcome><to-view-id>/result.xhtml</to-view-id></navigation-case>`
  → `return "redirect:/result"` in controller method

## HTTP Error Pages
Spring Boot shows a "Whitelabel Error Page" for 404s by default. If the Jakarta
app served custom error pages, you must replicate them exactly. Alternatively,
add `server.error.whitelabel.enabled=false` and provide your own error template.
