"""Reviewing GitHub pull requests: the Keel review pipeline of agent-design (`spec/review.md`, `spec/forge-on-keel/`)
with GitHub as the provider. One review is one pipeline run bound to one head SHA:

    context (deterministic)  checkout the exact SHA, build the diff and the existing threads        `diff`, `envelope`
    review (agent stage)     read-only tools over the checkout, findings through a completion gate    `tools`, `findings`
    post (deterministic)     drop repeats, rewrite outbound text, post one review if the head is current  `outbound`, `post`

`dispatcher` decides which PR heads to review and records each in the database so one head is reviewed once."""
