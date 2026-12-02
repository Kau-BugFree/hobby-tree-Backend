package com.hobbytree.hobbytree.domain.nextactivity.controller;

import com.hobbytree.hobbytree.domain.nextactivity.code.NextActivitySuccessCode;
import com.hobbytree.hobbytree.domain.nextactivity.dto.NextActivitiesResponse;
import com.hobbytree.hobbytree.domain.nextactivity.service.NextActivityRecommendationService;
import com.hobbytree.hobbytree.global.apiPayload.ApiResponse;
import jakarta.validation.constraints.Positive;
import lombok.RequiredArgsConstructor;
import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequiredArgsConstructor
@RequestMapping("/api/v1/user-hobbies")
public class NextActivityController {
  private final NextActivityRecommendationService service;

  @GetMapping("/{userHobbyId}/next-activities")
  public ResponseEntity<ApiResponse<NextActivitiesResponse>> nextActivities(
      @AuthenticationPrincipal Long userId, @PathVariable @Positive Long userHobbyId) {
    return ResponseEntity.ok()
        .cacheControl(CacheControl.noStore())
        .body(
            ApiResponse.onSuccess(
                NextActivitySuccessCode.NEXT_ACTIVITIES,
                service.nextActivities(userId, userHobbyId)));
  }
}
