# FishCompass Design System

## Aesthetic & Strategy
- **Register**: Product UI (`Restrained` color strategy, pure white work canvas + olive-tinted structural navigation layer).
- **Brand Seed**: `seed-174` (`oklch(0.350 0.075 110.0)` — sun-cured olive).
- **Color Rules**: 100% OKLCH CSS custom properties (`frontend/src/styles/tokens.css`), zero hex colors.

## Core Tokens (OKLCH)
- `--bg`: `oklch(1.000 0.000 0)`
- `--surface-subtle`: `oklch(0.972 0.007 110)`
- `--ink`: `oklch(0.185 0.015 110)`
- `--muted`: `oklch(0.475 0.013 110)`
- `--primary`: `oklch(0.355 0.078 112)` (white text `--on-primary`)
- `--accent`: `oklch(0.555 0.145 45)` (burnt terracotta, white text `--on-accent`)
- `--border`: `oklch(0.892 0.009 110)`

## Typography & Density
- System sans stack (`Inter`, `PingFang SC`, `Microsoft YaHei`, `system-ui`, `sans-serif`) + monospace for IDs/timestamps (`JetBrains Mono`, `Cascadia Code`, `monospace`).
- `font-variant-numeric: tabular-nums` on all prices, counts, ranks, and 7-day metrics.
- Dense operations table layout (`8/10` density), crisp `1px` borders, `8px`–`10px` max card radius, Lucide SVG icons only, `@media (prefers-reduced-motion: reduce)` honored.
