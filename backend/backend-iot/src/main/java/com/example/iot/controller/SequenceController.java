package com.example.iot.controller;

import com.example.iot.dto.request.SequenceCreateRequest;
import com.example.iot.dto.response.SequenceCreateResponse;
import com.example.iot.service.SequenceCreateService;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api")
public class SequenceController {
    private final SequenceCreateService service;

    public SequenceController(SequenceCreateService service) {
        this.service = service;
    }

    @PostMapping("/sequence/{patientId}")
    public SequenceCreateResponse createSequence(
            @PathVariable Long patientId,
            @RequestBody(required = false) SequenceCreateRequest request
    ) {
        Integer tries = (request == null) ? null : request.triesPerSession();
        return service.createTodaySequence(patientId, tries);
    }
}
