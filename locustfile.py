from locust import HttpUser, task, between
class DocuMindUser(HttpUser):
    wait_time=between(1,3)
    token=None
    def on_start(self):
        # Provide DOCUMIND_TEST_EMAIL and DOCUMIND_TEST_PASSWORD for a pre-created test account.
        import os
        r=self.client.post('/api/v1/auth/login',data={'username':os.getenv('DOCUMIND_TEST_EMAIL','load-test@example.com'),'password':os.getenv('DOCUMIND_TEST_PASSWORD','not-a-real-password')})
        if r.ok: self.token=r.json().get('access_token')
    @task(4)
    def health(self): self.client.get('/health')
    @task(3)
    def list_documents(self):
        if self.token: self.client.get('/api/v1/documents',headers={'Authorization':f'Bearer {self.token}'})
    @task(2)
    def dashboard(self):
        if self.token: self.client.get('/api/v1/dashboard/stats',headers={'Authorization':f'Bearer {self.token}'})
    @task(1)
    def search(self):
        if self.token: self.client.get('/api/v1/search',params={'q':'invoice'},headers={'Authorization':f'Bearer {self.token}'})
