//! Authenticated loopback-only gRPC simulator process.
use dashboard_core::{Action, PlcAdapter, Simulator};
use std::{io::{self, Write}, sync::Mutex};
use tokio_stream::wrappers::TcpListenerStream;
use tonic::{Request, Response, Status, transport::Server};

mod api { tonic::include_proto!("dashboard.v1"); }
use api::{dashboard_core_server::{DashboardCore, DashboardCoreServer}, Envelope};

struct Core { simulator: Mutex<Simulator>, token: String }

#[tonic::async_trait]
impl DashboardCore for Core {
    async fn exchange(&self, request: Request<Envelope>) -> Result<Response<Envelope>, Status> {
        let auth = request.metadata().get("authorization").and_then(|v| v.to_str().ok());
        if auth != Some(self.token.as_str()) { return Err(Status::unauthenticated("Invalid session")); }
        let payload = request.into_inner().payload;
        let action: Action = serde_json::from_slice(&payload).map_err(|_| Status::invalid_argument("Invalid action"))?;
        let mut simulator = self.simulator.lock().map_err(|_| Status::internal("Simulator unavailable"))?;
        let result = match simulator.execute(action) {
            Ok(s) => serde_json::json!({"snapshot":s}),
            Err(e) => serde_json::json!({"error":e}),
        };
        Ok(Response::new(Envelope { payload: serde_json::to_vec(&result).map_err(|_| Status::internal("Encoding failure"))? }))
    }
}

pub async fn serve() -> Result<(), Box<dyn std::error::Error>> {
    let token = std::env::var("DASHBOARD_IPC_TOKEN")?;
    if token.len()!=64 || !token.bytes().all(|b| b.is_ascii_hexdigit()) {
        return Err("Invalid IPC token".into());
    }
    let listener=tokio::net::TcpListener::bind("127.0.0.1:0").await?;
    let port=listener.local_addr()?.port();
    println!("GRPC_PORT={port}");
    io::stdout().flush()?;
    Server::builder().add_service(
        DashboardCoreServer::new(Core{simulator:Mutex::new(Simulator::default()),token})
        .max_decoding_message_size(65536)
        .max_encoding_message_size(1048576)
    ).serve_with_incoming(TcpListenerStream::new(listener)).await?;
    Ok(())
}
