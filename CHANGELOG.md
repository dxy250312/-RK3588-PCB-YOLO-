# Changelog

All notable changes to this project will be documented in this file.

The format follows the spirit of Keep a Changelog, and this project uses semantic versioning where practical.

## [Unreleased]

### Conveyor integration

- Added Arduino UNO firmware for infrared and isolated photoelectric sensing.
- Integrated a persistent Python bridge into the GTK application with GPIO-only as the default.
- Added board-ID checks, manual release for rejected boards, heartbeat timeout handling, protocol documentation and regression tests.


### Added

- Bilingual README with reproducible training and deployment workflow.
- Dataset documentation.
- Model documentation.
- YOLOv11-P2 PCB model configuration.
- RKNN conversion and inference scripts.
- GPIO helper script.
- GTK4/Vala UI source.
- Qt/C++ reference UI source.
- GitHub community files.

### Changed

- Repository layout cleaned for public release.
- Runtime paths changed to placeholder or relative paths.

### Removed

- Datasets, private images, model binaries, generated outputs, logs, and local-only files from the public repository.

## [0.1.0] - 2026-07-09

### Added

- Initial public source-code package.
