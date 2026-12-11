
pipeline {
    agent any

    stages {
        stage('Checkout Code') {
            steps {
                checkout scm
            }
        }

        stage('Install Dependencies') {
            steps {
                bat 'pip install -r requirements.txt'
            }
        }

        stage('Run Tests') {
            steps {
                bat 'python -m pytest tests/ -v'
            }
        }

        stage('Build Docker Image') {
            steps {
                bat 'docker build -t college-event-management:latest .'
            }
        }

        stage('Run Docker Container') {
            steps {
                withCredentials([string(credentialsId: 'slack-webhook', variable: 'SLACK_WEBHOOK')]) {
                    bat '''
                    docker stop college-events 2>NUL
                    docker rm college-events 2>NUL

                    docker run -d --name college-events ^
                    -p 5002:5002 ^
                    -e SLACK_WEBHOOK="%SLACK_WEBHOOK%" ^
                    college-event-management:latest
                    '''
                }
            }
        }
    }

    post {
        success {
            withCredentials([string(credentialsId: 'slack-webhook', variable: 'SLACK_WEBHOOK')]) {
                powershell '''
                    $body = @{
                        text = "SUCCESS: College Event Management build #$env:BUILD_NUMBER completed successfully! Jenkins: $env:BUILD_URL"
                    } | ConvertTo-Json

                    Invoke-RestMethod -Uri $env:SLACK_WEBHOOK -Method Post -ContentType "application/json" -Body $body
                '''
            }
        }

        failure {
            withCredentials([string(credentialsId: 'slack-webhook', variable: 'SLACK_WEBHOOK')]) {
                powershell '''
                    $body = @{
                        text = "FAILED: College Event Management build #$env:BUILD_NUMBER failed! Check Jenkins: $env:BUILD_URL"
                    } | ConvertTo-Json

                    Invoke-RestMethod -Uri $env:SLACK_WEBHOOK -Method Post -ContentType "application/json" -Body $body
                '''
            }
        }
    }
}
