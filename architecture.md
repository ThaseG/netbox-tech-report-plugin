# Architecture

```mermaid
sequenceDiagram
    autonumber
    participant P as NetBox Tech Report Plugin
    participant A as Report Agent<br/>(rules cache)
    participant M as Email Server<br/>(SMTP)
    actor R as Recipients

    rect rgba(100, 150, 255, 0.12)
    Note over P,M: 1. Rule setup / sync
    P-)A: Webhook: rule created / changed / deleted
    A->>P: REST API: GET all rules
    P-->>A: All rules (exact order)
    A->>A: Replace local rule set with the full list
    end

    rect rgba(255, 170, 80, 0.12)
    Note over P,M: 2. Event triggered
    P->>P: Rule condition met<br/>(e.g. license expires in 30 days)
    P-)A: Webhook: alert event + rule ID
    A->>A: Look up rule by ID in cache, build email
    A->>M: SMTP: send email for the alert rule
    M-)R: Deliver email to the rule's recipients
    end
```

**Legend:** `-)` async push (webhook / delivery) · `->>` request · `-->>` response · self-arrow = internal step
