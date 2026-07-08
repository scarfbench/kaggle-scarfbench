# SmallRye Reactive Messaging Configuration

## Channel Name Uniqueness
A channel name CANNOT be used for both incoming and outgoing.
- WRONG: `mp.messaging.incoming.cargo-handled...` AND `mp.messaging.outgoing.cargo-handled...`
- RIGHT: use distinct names: `mp.messaging.incoming.cargo-handled...` and `mp.messaging.outgoing.cargo-handled-out...`
- The `@Channel("name")` injection must match the direction-specific name

## JMS → SmallRye Migration
- JMS `@MessageDriven` → SmallRye `@Incoming` / `@Outgoing`
- JMS Queue/Topic config → `mp.messaging.incoming.*` / `mp.messaging.outgoing.*` properties
- JMS `@JMSConnectionFactory` → SmallRye connector configuration

## Common JMS → Quarkus Patterns
```properties
# JMS Queue → SmallRye incoming
mp.messaging.incoming.cargo-handled.connector=smallrye-jms
mp.messaging.incoming.cargo-handled.destination=cargoHandledQueue

# JMS Topic → SmallRye outgoing
mp.messaging.outgoing.cargo-handled-out.connector=smallrye-jms
mp.messaging.outgoing.cargo-handled-out.destination=cargoHandledTopic
```

## Artemis JMS Configuration (Quarkus)

When migrating an app that uses JMS with embedded Artemis to Quarkus:

### Option A: Use embedded Artemis (dev mode only)
```properties
quarkus.artemis.url=in-vm://0
quarkus.artemis.devservices.enabled=false
```

### Option B: Migrate to SmallRye Reactive Messaging (recommended)
Replace JMS `@MessageDriven` with SmallRye `@Incoming`/`@Outgoing` annotations.
See the channel configuration patterns above.
