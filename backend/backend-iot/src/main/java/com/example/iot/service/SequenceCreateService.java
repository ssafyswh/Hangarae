package com.example.iot.service;

import com.example.iot.domain.*;
import com.example.iot.dto.response.SequenceCreateResponse;
import com.example.iot.dto.response.SessionPlanDto;
import com.example.iot.repository.*;
import jakarta.transaction.Transactional;
import org.springframework.stereotype.Service;
import org.springframework.web.bind.support.SessionStatus;

import java.time.LocalDate;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;

@Service
public class SequenceCreateService {

    private final PatientRepository patientRepository;
    private final SequenceRepository sequenceRepo;
    private final SessionRepository sessionRepo;
    private final TryRepository tryRepo;
    private final ExercisePatientMappingRepository exercisePatientMappingRepository;

    public SequenceCreateService(
            SequenceRepository sequenceRepo,
            SessionRepository sessionRepo,
            TryRepository tryRepo,
            ExercisePatientMappingRepository assignRepo,
            PatientRepository patientRepository
    ) {
        this.sequenceRepo = sequenceRepo;
        this.sessionRepo = sessionRepo;
        this.tryRepo = tryRepo;
        this.exercisePatientMappingRepository = assignRepo;
        this.patientRepository = patientRepository;
    }

    @Transactional
    public SequenceCreateResponse createTodaySequence(Long patientId, Integer triesPerSessionOrNull) {
        int triesPerSession = (triesPerSessionOrNull == null || triesPerSessionOrNull <= 0) ? 10 : triesPerSessionOrNull;

        LocalDate today = LocalDate.now();

        // 정책 1) 오늘 ACTIVE 시퀀스가 이미 있으면 재사용 (중복 생성 방지)
        //var existing = sequenceRepo.findByPatient_IdOrderByStartedAtDesc(patientId, today, SequenceStatus.ACTIVE);
//        if (existing.isPresent()) {
//            return buildResponse(existing.get().getId());
//        }

        // 1) 오늘 할 운동 목록 조회 (exerciseId 리스트)
        var assigns = exercisePatientMappingRepository.findByPatient_Id(patientId);
        if (assigns.isEmpty()) {
            throw new IllegalStateException("해당 환자에게 오늘 할당된 운동이 없습니다.");
        }

        Patient patient = patientRepository.findById(patientId)
                .orElseThrow(() -> new IllegalArgumentException("Patient not found"));


        // 2) sequence 생성
        Sequence seq = new Sequence(patient);
        seq = sequenceRepo.save(seq);

        // 3) session + try 생성
        for (var a : assigns) {
            Long exerciseId = a.getExercise().getId();
            Exercise exercise = a.getExercise();

            Session session = new Session(seq, exercise);
            session.setStartedAt(LocalDateTime.now());
            session = sessionRepo.save(session);

            for (int i = 1; i <= triesPerSession; i++) {
                Try t = new Try(session);
                tryRepo.save(t);
            }
        }

        return buildResponse(seq.getId());
    }

    @Transactional
    public SequenceCreateResponse buildResponse(Long sequenceId) {
        var sessions = sessionRepo.findBySequence_IdOrderByStartedAtAsc(sequenceId);

        List<SessionPlanDto> result = new ArrayList<>();
        for (var s : sessions) {
            var tries = tryRepo.findBySession_IdOrderByStartedAtAsc(s.getId());
            var tryIds = tries.stream().map(Try::getId).toList();
            result.add(new SessionPlanDto(s.getId(), s.getExercise().getId(), tryIds));
        }

        return new SequenceCreateResponse(sequenceId, result);
    }

}
