package com.hobbytree.hobbytree.domain.nextactivity.client;

import java.util.List;
import tools.jackson.databind.JsonNode;

public record NextActivityProfileResponse(
    List<String> signals, JsonNode groupPreferences, String preferredDifficulty) {}
