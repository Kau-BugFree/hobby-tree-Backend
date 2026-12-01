package com.hobbytree.hobbytree.domain.experience.entity;

public enum ReservationStatus {
  // Preserved legacy states; API-37 creates CONFIRMED directly since #369 - see
  // ExperienceReservationService's class comment. Kept only for rows created before that.
  REQUESTED,
  REDIRECTED,
  PENDING_VERIFICATION,
  CONFIRMED,
  CANCELLED,
  ATTENDED
}
