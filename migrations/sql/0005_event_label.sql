-- A submission can name the event it came from ("Saturday practice round"). Free text is length-limited by a CHECK, never trusted by the UI.
ALTER TABLE submissions
  ADD COLUMN event_label text CHECK (event_label IS NULL OR length(event_label) BETWEEN 1 AND 80);
