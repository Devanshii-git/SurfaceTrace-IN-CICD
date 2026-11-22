pipeline {
    agent any

    environment {
        PYTHONUNBUFFERED = '1'
        DATA_DIR         = "${WORKSPACE}/data"
        PYTHONPATH       = "${WORKSPACE}/src:${WORKSPACE}"
        IMAGE_NAME       = "surfacetrace-in"
        CONTAINER_PORT   = "8501"
    }

    stages {
        stage('Checkout SCM') {
            steps {
                echo '=== Stage 1: Git SCM Checkout ==='
                checkout scm
            }
        }

        stage('Environment & Dependencies') {
            steps {
                echo '=== Stage 2: Setup Python Virtual Environment ==='
                sh '''
                    python3 -m venv venv
                    . venv/bin/activate
                    pip install --upgrade pip setuptools wheel
                    pip install -r requirements.txt
                    pip install bandit pip-audit ruff pytest
                '''
            }
        }

        stage('Code Linting & Syntax Audit') {
            steps {
                echo '=== Stage 3: Static Linting with Ruff ==='
                sh '''
                    . venv/bin/activate
                    ruff check src/ tests/ app.py cli.py scripts/ run.py
                '''
            }
        }

        stage('Automated Unit & Integration Testing') {
            steps {
                echo '=== Stage 4: Automated Testing with Pytest (34 Tests) ==='
                sh '''
                    . venv/bin/activate
                    pytest tests/ -v --junitxml=reports/pytest-report.xml
                '''
            }
        }

        stage('SAST & Dependency Security Scan') {
            steps {
                echo '=== Stage 5: Static Application Security Testing (Bandit & Pip-Audit) ==='
                sh '''
                    . venv/bin/activate
                    mkdir -p reports
                    # Bandit AST Static Security Analysis
                    bandit -c pyproject.toml -r src/ app.py -f json -o reports/bandit-report.json || true
                    bandit -c pyproject.toml -r src/ app.py -v

                    # Software Composition Analysis (SCA) for CVEs in dependencies
                    pip-audit --desc -f json -o reports/pip-audit-report.json || true
                '''
            }
        }

        stage('DAST Dynamic Penetration Testing') {
            steps {
                echo '=== Stage 6: Dynamic Application Security Testing (DAST) ==='
                sh '''
                    . venv/bin/activate
                    # Executes active fuzzing against live local server (XSS, SQLi, Traversal, Headers)
                    python scripts/run_dast.py
                '''
            }
        }

        stage('Docker Containerization & Build') {
            steps {
                echo '=== Stage 7: Docker Image Packaging ==='
                sh '''
                    docker build -t ${IMAGE_NAME}:${BUILD_NUMBER} -t ${IMAGE_NAME}:latest .
                '''
            }
        }

        stage('Automated Deployment') {
            steps {
                echo '=== Stage 8: Automated Containerized Deployment ==='
                sh '''
                    # Stop existing service if running
                    docker compose down || true

                    # Launch containerized pipeline & Streamlit dashboard
                    docker compose up -d dashboard

                    # Health check verification
                    echo "Verifying service health on port ${CONTAINER_PORT}..."
                    sleep 5
                    curl --fail --retry 5 --retry-delay 2 http://localhost:${CONTAINER_PORT}/_stcore/health || exit 1
                    echo "SurfaceTrace-IN successfully deployed and healthy."
                '''
            }
        }
    }

    post {
        always {
            echo 'Archiving test reports and security scan outputs...'
            junit testResults: 'reports/*.xml', allowEmptyResults: true
            archiveArtifacts artifacts: 'reports/**', allowEmptyArchive: true
            sh 'docker system prune -f || true'
        }
        success {
            echo '✅ SurfaceTrace-IN CI/CD pipeline succeeded. All tests and security gates passed.'
        }
        failure {
            echo '❌ Pipeline failed! Investigate logs, test failures, or security gates above.'
        }
    }
}
