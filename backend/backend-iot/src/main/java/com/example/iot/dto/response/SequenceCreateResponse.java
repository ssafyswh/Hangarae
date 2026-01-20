package com.example.iot.dto.response;

import java.util.List;

public record SequenceCreateResponse(
        Long sequenceId,
        List<SessionPlanDto> sessions
) {}