# syntax=docker/dockerfile:1
# Builds space-booking-api from a pinned commit of its public repository (the additional build context
# named "src", see compose.yaml) and attaches the OpenTelemetry Java agent. The application is NOT modified.

# ---- Build stage ----
FROM eclipse-temurin:21-jdk AS build
WORKDIR /workspace
COPY --from=src mvnw pom.xml ./
COPY --from=src .mvn .mvn
RUN --mount=type=cache,target=/root/.m2 ./mvnw -B -q dependency:go-offline
COPY --from=src src src
RUN --mount=type=cache,target=/root/.m2 ./mvnw -B -q package -DskipTests -Djacoco.skip=true \
    && mv target/space-booking-api-*.jar app.jar \
    && java -Djarmode=tools -jar app.jar extract --destination extracted

# ---- Runtime stage ----
FROM eclipse-temurin:21-jre-alpine
WORKDIR /app
RUN addgroup -S -g 10001 app && adduser -S -u 10001 -G app app

# The agent is pinned by version and verified by checksum.
ADD --chmod=644 --checksum=sha256:da44154cea128257779c8a782b9651fd7c0c6aa177cd3810f9a867ac8509555d \
    https://github.com/open-telemetry/opentelemetry-java-instrumentation/releases/download/v2.34.0/opentelemetry-javaagent.jar \
    /otel/opentelemetry-javaagent.jar

# ADD creates /otel readable by root only.
RUN chmod 755 /otel

COPY --from=build --chown=app:app /workspace/extracted/lib/ lib/
COPY --from=build --chown=app:app /workspace/extracted/app.jar app.jar

USER app
EXPOSE 8080
ENV SPRING_PROFILES_ACTIVE=prod \
    JAVA_TOOL_OPTIONS="-javaagent:/otel/opentelemetry-javaagent.jar -XX:MaxRAMPercentage=75 -XX:+ExitOnOutOfMemoryError"
ENTRYPOINT ["java", "-jar", "app.jar"]
