# CohereSpace

## Platform

CohereSpace is a web application for teams that write, review and maintain software requirements. The public homepage and the signed-in workspace share a React, TypeScript and Vite frontend.

## Who uses it

- Product managers coordinate decisions across owners and check the impact of scope changes.
- Business analysts turn stakeholder requests into specific, testable requirements and resolve missing details.
- Engineers trace dependencies and check the wording approved for implementation.

## What a review accomplishes

Teams import a specification or write requirements together. Each proposed change can be checked against existing work for conflicts, duplication, ambiguous wording, missing details and dependencies (US-05). A finding explains the concern. People decide how to resolve it, review the change and preserve the agreed version in a baseline.

## Public entry

[Desktop homepage](../docs/screenshots/home-desktop.webp) · [Mobile homepage](../docs/screenshots/home-mobile.webp)

A visitor should be able to compare two requirements, understand a finding and inspect a suggested fix before creating an account. The Atlas Banking examples are fictional and run locally in the browser. They require no documents, credentials or calls to an AI provider.

Registration follows the server setting (ADR-37). Open registration lets a new owner verify an email address and start a workspace. Otherwise a project manager supplies a join code. Returning members continue to their workspace or last project (US-19, US-24).

## Accessibility

Keep the review usable on phones and with a keyboard. Pair visual markers with text, identify AI suggestions and respect reduced motion preferences.
