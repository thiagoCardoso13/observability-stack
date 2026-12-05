// Realistic traffic for space-booking-api: browse, look at availability, sometimes book and cancel.
//
//   docker compose --profile load run --rm -e DURATION=10m -e RATE=5 k6
//
// RATE is iterations per second (each iteration is 3 to 6 requests). Users are created on the fly; every
// virtual user owns one account, so the "at most 3 active bookings" rule is never what fails.
import http from "k6/http";
import { check, sleep } from "k6";

const BASE_URL = __ENV.BASE_URL || "http://localhost:8081";
const RATE = Number(__ENV.RATE || 5);
const DURATION = __ENV.DURATION || "10m";
const BOOK_SHARE = Number(__ENV.BOOK_SHARE || 0.25);
const RUN_ID = __ENV.RUN_ID || String(Date.now());
const PASSWORD = "S3cure-pass!";

// 4xx answers are the application doing its job (a slot already taken is a 409). Only 5xx counts as failure.
http.setResponseCallback(http.expectedStatuses({ min: 200, max: 499 }));

export const options = {
  scenarios: {
    traffic: {
      executor: "constant-arrival-rate",
      rate: RATE,
      timeUnit: "1s",
      duration: DURATION,
      preAllocatedVUs: 20,
      maxVUs: 60,
    },
  },
  thresholds: __ENV.NO_THRESHOLDS
    ? {}
    : {
        http_req_failed: ["rate<0.01"],
        http_req_duration: ["p(95)<500"],
      },
};

const json = { headers: { "Content-Type": "application/json" } };
let session = null; // per virtual user: { token }

function signIn() {
  const email = `load-${RUN_ID}-vu${__VU}@example.com`;
  http.post(`${BASE_URL}/api/v1/auth/register`, JSON.stringify({ name: `Load ${__VU}`, email, password: PASSWORD }), json);
  const res = http.post(`${BASE_URL}/api/v1/auth/login`, JSON.stringify({ email, password: PASSWORD }), json);
  if (res.status === 200) {
    session = { token: res.json("accessToken") };
  }
}

function authed() {
  return { headers: { "Content-Type": "application/json", Authorization: `Bearer ${session.token}` } };
}

function pick(list) {
  return list[Math.floor(Math.random() * list.length)];
}

export default function () {
  // Browse.
  http.get(`${BASE_URL}/api/v1/locations`);
  const spaces = http.get(`${BASE_URL}/api/v1/spaces?size=20`);
  if (spaces.status !== 200) {
    sleep(0.2);
    return;
  }
  const space = pick(spaces.json("content"));

  // Look at a day between 2 and 6 days ahead (inside the 14 day window, outside the 2 hour cancel notice).
  const day = new Date(Date.now() + (2 + Math.floor(Math.random() * 5)) * 86400000).toISOString().slice(0, 10);
  const availability = http.get(`${BASE_URL}/api/v1/spaces/${space.id}/availability?date=${day}`, { tags: { name: "availability" } });
  check(availability, { "availability ok": (r) => r.status === 200 });

  // Some visitors book, then cancel so that the same account can go on.
  if (Math.random() < BOOK_SHARE && availability.status === 200) {
    if (!session) signIn();
    if (!session) return;
    const free = availability.json().filter((slot) => slot.available);
    if (free.length > 0) {
      const slot = pick(free);
      const booked = http.post(`${BASE_URL}/api/v1/bookings`, JSON.stringify({ spaceId: space.id, startsAt: slot.startsAt }), authed());
      if (booked.status === 401) session = null;
      if (booked.status === 201) {
        http.get(`${BASE_URL}/api/v1/bookings/me`, authed());
        http.del(`${BASE_URL}/api/v1/bookings/${booked.json("id")}`, null, authed());
      }
    }
  }
  sleep(0.1);
}
