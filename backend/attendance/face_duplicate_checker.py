
import sys
import json
import math
import numpy as np
import face_recognition


def is_valid_encoding(encoding):
    """Check that an encoding contains 128 finite numeric values."""

    if not isinstance(encoding, list) or len(encoding) != 128:
        return False

    for value in encoding:
        if (
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not math.isfinite(value)
        ):
            return False

    return True


def check_duplicate(
    new_encodings,
    existing_registrations,
    tolerance=0.45
):
    """
    Compare all new face views against existing students' face views.

    Returns duplicate=True when any face distance is within the
    configured threshold. Invalid data raises an error.
    """

    if not isinstance(new_encodings, dict):
        raise ValueError("New encodings must be a dictionary")

    if not isinstance(existing_registrations, list):
        raise ValueError("Existing registrations must be a list")

    # Validate all three new face encodings.
    for view_name in ("front", "left", "right"):
        if not is_valid_encoding(new_encodings.get(view_name)):
            raise ValueError(
                f"Invalid new encoding: {view_name}"
            )

    # Compare against each existing student's registration.
    for registration in existing_registrations:

        if not isinstance(registration, dict):
            raise ValueError("Invalid existing registration")

        other_student_id = registration.get("student_id")
        existing_views = registration.get("encodings")

        if not isinstance(existing_views, dict):
            raise ValueError("Invalid stored face encodings")

        for existing_view in ("front", "left", "right"):

            existing_encoding = existing_views.get(existing_view)

            if not is_valid_encoding(existing_encoding):
                raise ValueError(
                    f"Invalid stored encoding: {existing_view}"
                )

            # Compare each new view against this existing view.
            for new_view, new_encoding in new_encodings.items():

                existing_array = np.asarray(
                    [existing_encoding],
                    dtype=np.float64
                )

                new_array = np.asarray(
                    new_encoding,
                    dtype=np.float64
                )

                distances = face_recognition.face_distance(
                    existing_array,
                    new_array
                )

                distance = float(distances[0])

                if not math.isfinite(distance):
                    raise ValueError(
                        "Face comparison returned an invalid distance"
                    )

                if distance <= tolerance:
                    return {
                        "duplicate": True,
                        "student_id": other_student_id,
                        "new_view": new_view,
                        "existing_view": existing_view,
                        "distance": distance,
                        "tolerance": tolerance
                    }

    return {"duplicate": False}


if __name__ == "__main__":

    try:
        payload = json.load(sys.stdin)

        result = check_duplicate(
            payload.get("new_encodings"),
            payload.get("existing_registrations")
        )

        print(json.dumps(result))

    except Exception as exc:
        print(json.dumps({"error": str(exc)}))
        sys.exit(1)
