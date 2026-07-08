# WebSocket → Spring WebSocket Migration

## Jakarta WebSocket → Spring WebSocket
Jakarta EE `@ServerEndpoint` → Spring `@ServerEndpoint` with `spring-boot-starter-websocket`

**Critical**: Spring Boot's embedded Tomcat handles WebSocket differently from
Open Liberty. You must register the endpoint:

```java
@Configuration
public class WebSocketConfig {
    @Bean
    public ServerEndpointExporter serverEndpointExporter() {
        return new ServerEndpointExporter();
    }
}
```

Then the `@ServerEndpoint("/path")` class works as-is.

## Alternative: Spring STOMP
For more complex WebSocket usage, Spring provides STOMP over WebSocket:
```java
@Configuration
@EnableWebSocketMessageBroker
public class WebSocketConfig implements WebSocketMessageBrokerConfigurer {
    @Override
    public void registerStompEndpoints(StompEndpointRegistry registry) {
        registry.addEndpoint("/ws").withSockJS();
    }
}
```

This is more work but provides better integration with Spring Security.

## Session Management
Jakarta EE `@OnOpen` / `@OnClose` session tracking → Spring's `WebSocketHandler`
or keep `@ServerEndpoint` + `ServerEndpointExporter`.
