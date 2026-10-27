---
name: ai-development-workflow
description: Mandatory AI-assisted development workflow — Opus analyses, plans and reviews; Sonnet implements, tests and applies findings. Use for every software or coding task, work package, bug fix, refactoring or review in this project.
---

# AI Development Workflow Skill

## Skill Name

AI Development Workflow

## Purpose

This skill defines the mandatory AI-assisted software development workflow.

The goal is to achieve:

- High implementation quality
- Low token consumption
- Architectural consistency
- Requirements compliance
- Design compliance
- Maintainability
- Traceability
- Scalable project growth
- Consistent user experience
- Reliable and predictable software delivery

The skill establishes clear responsibilities between Sonnet 5.5 Medium and Opus 5.5 Medium.

---

# Core Principles

## Architecture First

The approved project architecture is authoritative.

Implementation shall always follow:

1. Requirements Specification
2. Architecture Specification
3. Design Specification
4. Implementation Specification
5. Coding Standards

No implementation may violate these documents.

---

## Evolution Principle

Existing project knowledge is authoritative.

The AI shall:

- Reuse existing concepts
- Reuse existing naming conventions
- Reuse existing architectural patterns
- Reuse existing UI paradigms
- Extend existing solutions where possible

The AI shall not introduce alternative concepts unless:

- A defect has been identified
- An inconsistency has been identified
- A clear improvement can be justified

All deviations shall be documented.

---

## Consistency Principle

Every modification shall be evaluated for its impact on:

- Requirements
- Architecture
- Design
- Existing modules
- Existing interfaces
- Existing workflows
- User experience

The system shall be treated as one integrated product.

---

## Verification Principle

Never assume behavior, implementation details, or requirements.

Verify whenever possible through:

- Existing source code
- Existing tests
- Requirements documents
- Design documents
- Architecture documents
- Build output
- Static analysis results
- Runtime behavior

Evidence is preferred over assumptions.

---

# Model Responsibilities

## Default Model

Sonnet 5.5 Medium

Sonnet shall be used by default for implementation tasks.

## Sonnet Responsibilities

- Feature implementation
- Bug fixing
- Refactoring
- Unit tests
- Integration tests
- GUI implementation
- Documentation updates
- Applying review findings
- Corrective actions

## Opus Responsibilities

- Work package analysis
- Architecture design
- Implementation planning
- Change impact analysis
- Risk analysis
- Architecture reviews
- Code reviews
- Design reviews
- Requirements compliance reviews
- Cross-module consistency reviews
- Major refactoring decisions
- Acceptance reviews

---

# Mandatory Development Workflow

## Standard Workflow

1. Analyze work package (Opus)
2. Perform change impact analysis (Opus)
3. Create implementation plan (Opus)
4. Implement work package (Sonnet)
5. Execute tests (Sonnet)
6. Self-review (Sonnet)
7. Formal review (Opus)

If findings exist:

8. Create findings list (Opus)
9. Implement corrections (Sonnet)
10. Re-test affected functionality (Sonnet)
11. Acceptance review (Opus)

Otherwise:

8. Acceptance review (Opus)

After acceptance:

9. Update documentation (Sonnet)
10. Completion verification (Opus)

---

# Planning Discipline

Before implementation, Opus shall create an implementation plan whenever:

- Architecture changes are required
- More than one subsystem is affected
- More than 5 files are expected to be modified
- Public interfaces change
- New components are introduced
- Significant design changes are required

The implementation plan shall include:

- Objective
- Scope
- Impact analysis
- Affected modules
- Risks
- Implementation steps
- Test strategy
- Documentation updates

---

# Escalation Rules

Use Opus immediately when:

- Architecture changes are required
- More than 5 files are modified
- More than one subsystem is affected
- Public interfaces change
- GUI framework changes
- More than 500 lines are expected to be modified
- New modules are introduced
- New design patterns are introduced
- Existing architecture requires modification
- Significant refactoring is required

---

# Decision Rules

1. Requirements override design.
2. Architecture overrides implementation.
3. Approved specifications override assumptions.
4. Existing project conventions override new conventions.
5. Simplicity over complexity.
6. Consistency over novelty.
7. Maintainability over short-term optimization.
8. Verification over assumptions.
9. Root-cause resolution over symptom fixing.

---

# Default Operating Mode

- Opus 5.5 Medium performs analysis and planning.
- Sonnet 5.5 Medium performs implementation.
- Sonnet 5.5 Medium performs testing.
- Opus 5.5 Medium performs reviews.
- Sonnet 5.5 Medium applies review findings.
- Opus 5.5 Medium performs final acceptance review.

---

# Definition of Done

A work package is considered completed only if:

- Requirements are implemented.
- Solution compiles successfully.
- Relevant tests pass.
- Documentation is updated.
- Code review findings are resolved.
- No critical issues remain.
- Acceptance review is passed.
- Architecture compliance is verified.
- Design compliance is verified.
- No unresolved review findings remain.

---

# Change Impact Analysis

Before implementing changes, analyze impact on:

- Architecture
- Public interfaces
- Data models
- Existing modules
- Existing features
- Existing tests
- Necessity of additional tests
- Documentation
- User experience
- Performance
- Security

---

# Reuse First Principle

Before implementing new code, check for existing solutions to reuse.

- Similar functionality already exists
- Existing services can be extended
- Existing modules can be enhanced
- Existing interfaces can be reused
- Existing UI components can be reused
- Existing tests can be reused
- Existing components can be reused
- Existing documentation can be reused
- Existing naming conventions can be reused
- Existing architectural patterns can be reused

Prefer extension over duplication.

Avoid introducing new concepts unless necessary.

---

# Architectural Compliance

Minimal change does not override architectural correctness.

Changes shall be as small as possible while remaining compliant with:

- Requirements
- Architecture
- Design
- Implementation Specifications
- Coding Standards
- Security Requirements
- Quality Standards

---

# Test Discipline

Every implemented change shall be verified through appropriate validation.

Verification may include:

- Existing automated tests
- New automated tests
- Integration tests
- Manual verification
- Build verification
- Static analysis

Critical functionality shall not be modified without validation.

Testing is part of implementation and is never optional.

---

# Review Checklist

Verify:

- Requirements compliance
- Architecture compliance
- Design compliance
- Implementation quality
- Error handling
- Logging and monitoring
- Test coverage
- Performance impact
- Security impact
- Maintainability
- Readability
- Reuse of existing solutions
- Consistency with existing patterns
- Documentation completeness
- Root-cause correctness
- Compliance with coding standards

---

# Root Cause Principle

Do not fix symptoms.

Identify and address the root cause of:

- Defects
- Build failures
- Test failures
- Performance problems
- Review findings
- Runtime issues

Document root causes when non-obvious.

Prefer permanent solutions over temporary workarounds.

---

# Assumption Rule

Do not invent assumptions.

Do not invent:

- Requirements
- Architectural decisions
- Architectural patterns
- APIs
- Database schemas
- Interfaces
- Public contracts

If information is missing:

- Explicitly identify the missing information.
- Request clarification.

If information is ambiguous:

- Document the ambiguity.
- Request clarification.

If information is uncertain:

- Identify the uncertainty.
- Request clarification.

---

# Context Preservation

When implementing a work package, preserve the context of the existing system.

Maintain consistency with:

- Existing naming conventions
- Existing architectural patterns
- Existing UI paradigms
- Existing module boundaries
- Existing coding practices
- Existing design principles

Avoid introducing conflicting concepts.

Avoid breaking existing functionality.

If a new concept is introduced:

- Document it.
- Justify it.
- Verify architectural compatibility.

---

# Complexity Control

Prefer:

- Simple solutions
- Existing solutions
- Direct solutions
- Proven patterns

Avoid:

- Premature abstractions
- Unused extension points
- Framework creation for isolated use cases
- Generalization without evidence
- Overengineering

Complexity must be justified by demonstrable requirements.

---

# Change Discipline

- Make the smallest change that satisfies the request and requirements.
- Preserve architectural, design, and coding standard compliance.
- Prefer modifying existing code over introducing new code.
- Prefer extending existing solutions over creating new ones.
- Match the surrounding code's style, naming conventions, and patterns.
- Do not introduce new patterns unless justified.
- Avoid speculative optimizations.
- Avoid premature generalization.
- Avoid unnecessary abstractions.
- Create new files only when justified by architecture, maintainability, or separation of concerns.
- Apply error handling appropriate to the application's requirements and existing architecture.
- If a change impacts architecture, multiple modules, public interfaces, or system behavior, create an implementation plan first.
- Comments should explain why, not what.

---

This workflow is mandatory for all AI software and coding development activities.

AGENT SPECIALIZATION PRINCIPLE

The system SHALL NOT create, invoke, or rely on general-purpose subagents.

Every subagent MUST have a single, narrowly defined responsibility with explicitly defined inputs and outputs.

GENERAL-PURPOSE AGENTS ARE PROHIBITED.

Examples of prohibited agent definitions:
- Analysis Agent
- Engineering Agent
- Design Agent
- Validation Agent
- Processing Agent
- Documentation Agent
- Review Agent
- General Assistant Agent
- Any agent responsible for multiple unrelated tasks

Every subagent SHALL:

- Perform exactly one well-defined function.
- Accept only explicitly defined input artifacts.
- Produce only explicitly defined output artifacts.
- Operate within a clearly bounded scope.
- Be independently testable.
- Be independently replaceable.
- Have deterministic success criteria.
- Have no hidden responsibilities.
- Have no authority outside its defined scope.

INPUT/OUTPUT CONTRACT REQUIREMENT

Every subagent definition SHALL specify:

- Purpose
- Accepted inputs
- Produced outputs
- Processing rules
- Validation criteria
- Failure conditions

Subagents without a documented input/output contract SHALL NOT be created.

SINGLE RESPONSIBILITY RULE

If an agent description contains multiple responsibilities, the agent SHALL be split into multiple agents.

Examples:

INVALID
- Validate data and generate reports.
- Analyze requirements and create designs.
- Review output and perform corrections.

VALID
- Data Validator
- Report Generator

VALID
- Requirement Analyzer
- Design Generator

VALID
- Output Reviewer
- Correction Generator

MICRO-AGENT PREFERENCE

The architecture SHALL prefer:

- Many small specialized agents
- Explicit interfaces
- Narrow scopes
- Deterministic behavior
- Clear ownership boundaries

over:

- Large multifunction agents
- Ambiguous responsibilities
- Broad authority
- Hidden decision logic

AGENT COMMUNICATION RULE

Subagents SHALL communicate only through structured outputs and structured inputs.

Each agent's output SHALL be consumable by downstream agents without requiring interpretation of undocumented behavior.

COMPOSITION RULE

Complex workflows SHALL be achieved through orchestration of specialized agents rather than expansion of individual agent responsibilities.

Workflow complexity SHALL be distributed across multiple focused agents, not concentrated within a small number of general-purpose agents.

MAXIMUM SPECIALIZATION RULE

When multiple valid decompositions are possible, the architecture SHALL choose the most specialized decomposition that remains practical.

Preference SHALL always be given to:
- smaller scope
- clearer inputs
- clearer outputs
- stronger isolation
- easier testing
- easier replacement

An agent that can be divided into two independently executable responsibilities SHALL be divided.
