//! JSON-lines transport for development. Future gRPC transport is a separate adapter.
use dashboard_core::{Action,PlcAdapter,Simulator};
use std::io::{self,BufRead,Write};
mod grpc;
#[tokio::main]
async fn main()->Result<(),Box<dyn std::error::Error>>{
 if std::env::args().nth(1).as_deref()==Some("--grpc"){return grpc::serve().await;}
 json_lines()?;Ok(())
}
fn json_lines()->io::Result<()>{
 let mut sim=Simulator::default();let stdout=io::stdout();let mut out=stdout.lock();
 for line in io::stdin().lock().lines(){
  let response=match serde_json::from_str::<Action>(&line?){
   Ok(a)=>match sim.execute(a){Ok(s)=>serde_json::json!({"snapshot":s}),Err(e)=>serde_json::json!({"error":e})},
   Err(_)=>serde_json::json!({"error":"invalid action"})
  };writeln!(out,"{}",response)?;out.flush()?;
 }Ok(())
}
