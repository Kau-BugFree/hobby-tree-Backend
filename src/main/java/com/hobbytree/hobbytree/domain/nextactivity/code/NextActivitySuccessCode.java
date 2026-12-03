package com.hobbytree.hobbytree.domain.nextactivity.code;

import com.hobbytree.hobbytree.global.apiPayload.code.BaseSuccessCode;
import lombok.AllArgsConstructor;
import lombok.Getter;
import org.springframework.http.HttpStatus;

@Getter
@AllArgsConstructor
public enum NextActivitySuccessCode implements BaseSuccessCode {
  NEXT_ACTIVITIES(HttpStatus.OK, "NEXTACTIVITY200_1", "다음 활동 추천을 조회했습니다.");

  private final HttpStatus status;
  private final String code;
  private final String message;
}
