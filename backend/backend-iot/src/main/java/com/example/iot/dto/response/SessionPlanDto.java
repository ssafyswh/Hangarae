package com.example.iot.dto.response;

import java.util.List;

public record SessionPlanDto(
        Long sessionId,
        Long exerciseId,
        List<Long> tryIds
) {}