CREATE SCHEMA IF NOT EXISTS FITTAU;
USE FITTAU;

-- כיבוי זמני רק כדי ליצור את הטבלאות לפי הסדר שלך (1 עד 10), ומחזירים בסוף
SET FOREIGN_KEY_CHECKS = 0;

-- 1. מתאמן (Trainee)
CREATE TABLE Trainee (
    trainee_id                    CHAR(9)      NOT NULL,               -- ת"ז מתאמן
    email                         VARCHAR(255) NOT NULL,               -- דוא"ל
    password                      VARCHAR(255) NOT NULL,               -- סיסמה
    birth_date                    DATE         NOT NULL,               -- תאריך לידה
    first_name                    VARCHAR(50)  NOT NULL,               -- שם פרטי
    last_name                     VARCHAR(50)  NOT NULL,               -- שם משפחה
    phone_number                  VARCHAR(20)  NOT NULL,               -- מספר טלפון
    registration_date             DATE         NOT NULL,               -- תאריך רישום למערכת
    city                          VARCHAR(100) NOT NULL,               -- עיר
    street                        VARCHAR(100) NOT NULL,               -- רחוב
    house_number                  VARCHAR(10)  NOT NULL,               -- מספר בית
    is_approved_by_manager        BOOLEAN      NOT NULL DEFAULT FALSE, -- אושר ע"י מנהל
    has_signed_health_declaration BOOLEAN      NOT NULL DEFAULT FALSE, -- חתום על הצהרת בריאות

    PRIMARY KEY (trainee_id),
    UNIQUE (email)
);
-- סיכום Trainee: PK: 1 | FK: 0 | UNIQUE: 1 (email) | CHECK: 0 | DEFAULT: 2 (FALSE לשני הבוליאנים)

-- 2. מנהל (Manager)
CREATE TABLE Manager (
    manager_id   CHAR(9)      NOT NULL, -- ת"ז מנהל
    email        VARCHAR(255) NOT NULL, -- דוא"ל
    password     VARCHAR(255) NOT NULL, -- סיסמה
    birth_date   DATE         NOT NULL, -- תאריך לידה
    first_name   VARCHAR(50)  NOT NULL, -- שם פרטי
    last_name    VARCHAR(50)  NOT NULL, -- שם משפחה
    phone_number VARCHAR(20)  NOT NULL, -- מספר טלפון

    PRIMARY KEY (manager_id),
    UNIQUE (email)
);
-- סיכום Manager: PK: 1 | FK: 0 | UNIQUE: 1 (email) | CHECK: 0

-- 3. מועד קבוע (Fixed_Slot)
CREATE TABLE Fixed_Slot (
    day_of_week  VARCHAR(20) NOT NULL, -- יום
    start_time   TIME        NOT NULL, -- שעת התחלה
    workout_type VARCHAR(20) NOT NULL, -- סוג אימון

    PRIMARY KEY (day_of_week, start_time),
    CHECK (day_of_week IN ('Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday')),
    CHECK (workout_type IN ('regular', 'special'))
);
-- סיכום Fixed_Slot: PK: 1 מורכב (2 עמודות) | FK: 0 | UNIQUE: 0 | CHECK: 2

-- 4. רכישה (Purchase)
CREATE TABLE Purchase (
    trainee_id         CHAR(9)       NOT NULL, -- ת"ז מתאמן (FK)
    plan_name          VARCHAR(100)  NOT NULL, -- שם מסלול מנוי (FK)
    start_date         DATE          NOT NULL, -- תאריך התחלה
    end_date           DATE          NOT NULL, -- תאריך סיום
    purchase_date      DATE          NOT NULL, -- מועד רכישה
    actual_amount_paid DECIMAL(10,2) NOT NULL, -- סכום ששולם בפועל

    PRIMARY KEY (trainee_id, purchase_date),
    FOREIGN KEY (trainee_id) REFERENCES Trainee(trainee_id),
    FOREIGN KEY (plan_name) REFERENCES Subscription_Plan(plan_name),
    CHECK (start_date >= purchase_date),
    CHECK (end_date > start_date),
    CHECK (actual_amount_paid >= 0)
);
-- סיכום Purchase: PK: 1 מורכב (2 עמודות) | FK: 2 (Trainee, Subscription_Plan) | UNIQUE: 0 | CHECK: 3

-- 5. מאמן (Trainer)
CREATE TABLE Trainer (
    trainer_id   CHAR(9)     NOT NULL, -- ת"ז מאמן
    first_name   VARCHAR(50) NOT NULL, -- שם פרטי
    last_name    VARCHAR(50) NOT NULL, -- שם משפחה
    birth_date   DATE        NOT NULL, -- תאריך לידה
    removal_date DATE        NULL,     -- תאריך הסרה (NULL כל עוד פעיל)
    phone_number VARCHAR(20) NOT NULL, -- מספר טלפון

    PRIMARY KEY (trainer_id)
);
-- סיכום Trainer: PK: 1 | FK: 0 | UNIQUE: 0 | CHECK: 0 | מותר NULL: removal_date

-- 6. אימון (Workout)
CREATE TABLE Workout (
    workout_date DATE         NOT NULL, -- תאריך
    day_of_week  VARCHAR(20)  NOT NULL, -- יום (FK)
    start_time   TIME         NOT NULL, -- שעת התחלה (FK)
    workout_name VARCHAR(100) NULL,     -- שם אימון (FK, NULL באימון רגיל)
    manager_id   CHAR(9)      NOT NULL, -- ת"ז מנהל (FK)
    trainer_id   CHAR(9)      NOT NULL, -- ת"ז מאמן (FK)

    PRIMARY KEY (workout_date, start_time),
    FOREIGN KEY (day_of_week, start_time) REFERENCES Fixed_Slot(day_of_week, start_time),
    FOREIGN KEY (workout_name) REFERENCES Special_Workout(workout_name),
    FOREIGN KEY (manager_id) REFERENCES Manager(manager_id),
    FOREIGN KEY (trainer_id) REFERENCES Trainer(trainer_id)
);
-- סיכום Workout: PK: 1 מורכב (2 עמודות) | FK: 4 (Fixed_Slot מרוכב, Special_Workout, Manager, Trainer) | UNIQUE: 0 | CHECK: 0 | מותר NULL: workout_name

-- 7. אימון מיוחד (Special_Workout)
CREATE TABLE Special_Workout (
    workout_name       VARCHAR(100)  NOT NULL, -- שם אימון
    registration_price DECIMAL(10,2) NOT NULL, -- מחיר הרשמה
    difficulty_level   INT           NOT NULL, -- דרגת קושי (1 עד 5)
    max_participants   INT           NOT NULL, -- מספר משתתפים מירבי (1 עד 20)

    PRIMARY KEY (workout_name),
    CHECK (registration_price > 0),
    CHECK (difficulty_level BETWEEN 1 AND 5),
    CHECK (max_participants BETWEEN 1 AND 20)
);
-- סיכום Special_Workout: PK: 1 | FK: 0 | UNIQUE: 0 | CHECK: 3

-- 8. מסלול מנוי (Subscription_Plan)
CREATE TABLE Subscription_Plan (
    plan_name       VARCHAR(100)  NOT NULL, -- שם מסלול מנוי
    duration_months INT           NOT NULL, -- משך זמן בחודשים
    price           DECIMAL(10,2) NOT NULL, -- מחיר

    PRIMARY KEY (plan_name),
    CHECK (duration_months IN (1, 12)),
    CHECK (price >= 0)
);
-- סיכום Subscription_Plan: PK: 1 | FK: 0 | UNIQUE: 0 | CHECK: 2

    
-- 9. הרשמה (Registration)
CREATE TABLE Registration (
    trainee_id            CHAR(9)       NOT NULL,                  -- ת"ז מתאמן (FK)
    workout_date          DATE          NOT NULL,                  -- תאריך (FK)
    start_time            TIME          NOT NULL,                  -- שעת התחלה (FK)
    registration_datetime DATETIME      NOT NULL,                  -- מועד ההרשמה
    registration_status   VARCHAR(20)   NOT NULL DEFAULT 'active', -- סטטוס ההרשמה
    actual_amount_paid    DECIMAL(10,2) NOT NULL DEFAULT 0.00,     -- סכום ששולם בפועל
    cancellation_datetime DATETIME      NULL DEFAULT NULL,         -- מועד ביטול

    PRIMARY KEY (trainee_id, workout_date, start_time),
    FOREIGN KEY (trainee_id) REFERENCES Trainee(trainee_id),
    FOREIGN KEY (workout_date, start_time) REFERENCES Workout(workout_date, start_time),
    CHECK (registration_status IN ('active', 'cancelled')),
    CHECK (actual_amount_paid >= 0),
    CHECK ((registration_status = 'active' AND cancellation_datetime IS NULL) OR (registration_status = 'cancelled' AND cancellation_datetime IS NOT NULL)),
    CHECK (cancellation_datetime IS NULL OR cancellation_datetime >= registration_datetime)
);
-- סיכום Registration: PK: 1 מורכב (3 עמודות) | FK: 2 (Trainee, Workout מרוכב) | UNIQUE: 0 | CHECK: 4 | DEFAULT: 3 | מותר NULL: cancellation_datetime

-- 10. הסמכות מאמן לאמן (Trainer_Certification)
CREATE TABLE Trainer_Certification (
    trainer_id   CHAR(9)      NOT NULL, -- ת"ז מאמן (FK)
    workout_name VARCHAR(100) NOT NULL, -- שם אימון (FK)

    PRIMARY KEY (trainer_id, workout_name),
    FOREIGN KEY (trainer_id) REFERENCES Trainer(trainer_id),
    FOREIGN KEY (workout_name) REFERENCES Special_Workout(workout_name)
);
-- סיכום Trainer_Certification: PK: 1 מורכב (2 עמודות) | FK: 2 (Trainer, Special_Workout) | UNIQUE: 0 | CHECK: 0

-- החזרת בדיקת המפתחות הזרים לפעילות רגילה
SET FOREIGN_KEY_CHECKS = 1;