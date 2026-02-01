# BedJet CLI Makefile

BINARY_NAME := bedjet-cli
BIN_DIR := bin
GO := go

LDFLAGS := -s -w

.PHONY: help build clean run

help:
	@echo "Usage: make [target]"
	@echo ""
	@echo "Targets:"
	@echo "  build   Build the binary to $(BIN_DIR)/$(BINARY_NAME)"
	@echo "  clean   Remove build artifacts"
	@echo "  run     Build and run the CLI"
	@echo "  help    Show this help"

build:
	$(GO) mod tidy
	@mkdir -p $(BIN_DIR)
	$(GO) build -ldflags "$(LDFLAGS)" -o $(BIN_DIR)/$(BINARY_NAME) .

clean:
	rm -rf $(BIN_DIR)

run: build
	./$(BIN_DIR)/$(BINARY_NAME)
