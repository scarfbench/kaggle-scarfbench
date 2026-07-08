# SmallRye Reactive Messaging Configuration

## Channel Name Uniqueness
- A channel name CANNOT be used for both incoming and outgoing
- WRONG: `mp.messaging.incoming.kitchen-in...` AND `mp.messaging.outgoing.kitchen-in...`
- RIGHT: use distinct names: `mp.messaging.incoming.kitchen-in...` and `mp.messaging.outgoing.kitchen-out...`
- The `@Channel("name")` injection must match the direction-specific name

## Common Spring → Quarkus Messaging Migration
- Spring `@StreamListener` / `@SendTo` → SmallRye `@Incoming` / `@Outgoing`
- Spring Cloud Stream bindings → `mp.messaging.incoming.*` / `mp.messaging.outgoing.*` properties
- Spring `@EnableBinding` → remove (SmallRye auto-discovers channels from annotations)
