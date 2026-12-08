//! Deterministic software PLC. No hardware writes are implemented.
use serde::{Deserialize,Serialize};
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Telegram {
 pub revision:u64,pub sequence_on:bool,pub bench_status:u8,pub machine_mode:u8,
 pub heartbeat:u16,pub step:u16,pub interlock_id:u16,pub popup_id:u16,
 pub pc_command:u16,pub request_id:u64,pub pc_ack:u16,pub faults:Vec<i32>,
 pub connected:bool,pub elapsed_ms:u64,pub speed:f64,pub torque:f64,pub pressure:f64,
 pub temperature:f64,pub power:f64,pub rig_runtime_ms:u64,pub cycle_time_ms:u64,
 // Independent simulated servo feedback, not drive commands.
 pub lh_servo_position:f64,pub rh_servo_position:f64,pub lh_servo_velocity:f64,pub rh_servo_velocity:f64,
 pub telegram_words:Vec<u16>,pub fault_words:Vec<u16>
}
impl Default for Telegram {
 fn default()->Self {Self{revision:0,sequence_on:false,bench_status:0,machine_mode:0,heartbeat:0,step:0,interlock_id:0,popup_id:0,pc_command:0,request_id:0,pc_ack:0,faults:vec![-1;50],connected:true,elapsed_ms:0,speed:0.,torque:0.,pressure:0.,temperature:30.,power:0.,rig_runtime_ms:0,cycle_time_ms:0,lh_servo_position:0.,rh_servo_position:0.,lh_servo_velocity:0.,rh_servo_velocity:0.,telegram_words:vec![0;200],fault_words:vec![65535;50]}}
}
#[derive(Debug,Deserialize)]
#[serde(tag="action",rename_all="snake_case")]
pub enum Action { Poll{dt_ms:u64}, Start, Stop, Fault{index:usize,id:i32}, ClearFault{index:usize}, Connect{enabled:bool}, Request{command:u16}, Ack{command:u16,request_id:u64}, FaultAck, Popup{id:u16}, Interlock{id:u16}, InjectAckFailure{count:u16} }
/// The adapter boundary supports future HIL implementations; simulator is the only implementation.
pub trait PlcAdapter { fn execute(&mut self, action:Action)->Result<Telegram,&'static str>; }
#[derive(Default)]
pub struct Simulator { state:Telegram, ack_failures:u16 }
impl PlcAdapter for Simulator {
 fn execute(&mut self,action:Action)->Result<Telegram,&'static str>{
  let s=&mut self.state;
  let poll_dt=if let Action::Poll{dt_ms}=&action{*dt_ms}else{0};
  match action {
   Action::Poll{dt_ms}=>{if dt_ms>10000{return Err("invalid poll interval");}if s.connected{s.heartbeat=s.heartbeat.wrapping_add(1);}if s.sequence_on{s.elapsed_ms+=dt_ms;s.rig_runtime_ms+=dt_ms;}},
   Action::Start=>{if !s.connected||s.sequence_on||s.faults.iter().any(|x|*x != -1){return Err("start unavailable");}s.sequence_on=true;s.elapsed_ms=0;s.step=2;s.pc_ack=0;},
   Action::Stop=>{s.sequence_on=false;s.pc_command=0;s.step=0;s.popup_id=0;s.interlock_id=0;},
   Action::Fault{index,id}=>{if id == -1 || id < i16::MIN as i32 || id > i16::MAX as i32{return Err("invalid fault ID");}*s.faults.get_mut(index).ok_or("invalid index")?=id;s.popup_id=0;s.pc_command=0;},
   Action::ClearFault{index}=>{*s.faults.get_mut(index).ok_or("invalid index")?=-1;},
   Action::Connect{enabled}=>s.connected=enabled,
   Action::Request{command}=>{if !s.connected||!s.sequence_on||s.pc_command!=0||s.faults.iter().any(|x|*x != -1)||![1,2,6].contains(&command){return Err("request unavailable");}s.request_id+=1;s.pc_command=command;s.pc_ack=0;},
   Action::Ack{command,request_id}=>{if !s.connected||s.pc_command==0||s.pc_command!=command||s.request_id!=request_id{return Err("ack mismatch");}if self.ack_failures>0{self.ack_failures-=1;return Err("injected acknowledgement failure");}s.pc_ack=command;s.pc_command=0;if command==2{s.step=12;}},
   Action::FaultAck=>{if !s.connected{return Err("offline");}},
   Action::Popup{id}=>{s.popup_id=id;},
   Action::Interlock{id}=>{s.interlock_id=id;},
   Action::InjectAckFailure{count}=>{if count>20{return Err("too many injected failures");}self.ack_failures=count;}
  }
  let fault=s.faults.iter().any(|x|*x != -1);
  s.bench_status=if fault{2}else if s.sequence_on{1}else{0};
  let running=s.sequence_on&&!fault&&s.interlock_id==0&&s.step==12;
  // Demo motion in millimetres (200 mm simulated stroke). Each head has independent feedback.
  // A disconnected/faulted/idle simulator holds position; no fictitious homing.
  s.lh_servo_velocity=0.;s.rh_servo_velocity=0.;
  if poll_dt>0 && s.connected && running {
   let phase=s.elapsed_ms%10000;
   let target=if phase<6000{200.}else{0.};
   let dt=poll_dt as f64/1000.;
   let lh=(target-s.lh_servo_position).clamp(-60.*dt,60.*dt);
   let rh=(target-s.rh_servo_position).clamp(-48.*dt,48.*dt);
   s.lh_servo_position+=lh;s.rh_servo_position+=rh;
   s.lh_servo_velocity=lh/dt;s.rh_servo_velocity=rh/dt;
  }
  let t=s.elapsed_ms as f64/1000.;
  s.speed=if running{1450.+60.*t.sin()}else{0.};
  s.torque=if running{245.+18.*t.cos()}else{0.};
  s.pressure=if s.sequence_on{12.4}else{0.};
  s.temperature=if running{62.+(t*0.1).sin()}else{30.};
  s.power=s.speed*s.torque*std::f64::consts::TAU/60000.;
  s.cycle_time_ms=s.elapsed_ms%165000;s.revision+=1;
  // Emulated D-memory, independent of dashboard's configurable decoder.
  for (offset,value) in [(0,s.lh_servo_position),(4,s.lh_servo_velocity),(8,s.rh_servo_position),(12,s.rh_servo_velocity),(20,s.speed),(22,s.torque),(24,s.pressure),(26,s.temperature),(28,s.power)] {
   let bits=(value as f32).to_bits();
   s.telegram_words[offset]=bits as u16;s.telegram_words[offset+1]=(bits>>16) as u16;
  }
  for (offset,value) in [(30,s.sequence_on as u16),(31,s.bench_status as u16),(32,s.machine_mode as u16),(33,s.heartbeat),(34,s.step),(35,s.interlock_id),(36,s.popup_id),(37,s.pc_command),(38,s.pc_ack),(39,s.connected as u16)] {
   s.telegram_words[offset]=value;
  }
  for (offset,value) in [(40,s.revision),(44,s.request_id),(48,s.elapsed_ms),(52,s.rig_runtime_ms),(56,s.cycle_time_ms)] {
   for i in 0..4 {s.telegram_words[offset+i]=(value>>(16*i)) as u16;}
  }
  for (word,id) in s.fault_words.iter_mut().zip(s.faults.iter()){*word=*id as i16 as u16;}
  Ok(s.clone())
 }
}
#[cfg(test)]
mod tests{
 use super::*;
 #[test]fn lifecycle(){let mut s=Simulator::default();s.execute(Action::Start).unwrap();let r=s.execute(Action::Request{command:2}).unwrap();assert!(s.execute(Action::Ack{command:2,request_id:r.request_id+1}).is_err());s.execute(Action::Ack{command:2,request_id:r.request_id}).unwrap();assert!(s.execute(Action::Poll{dt_ms:50}).unwrap().speed>0.);assert!(!s.execute(Action::Stop).unwrap().sequence_on);}
 #[test]fn fault_ack_does_not_clear(){let mut s=Simulator::default();s.execute(Action::Fault{index:0,id:205}).unwrap();assert_eq!(s.execute(Action::FaultAck).unwrap().faults[0],205);assert_eq!(s.execute(Action::ClearFault{index:0}).unwrap().bench_status,0);}
 #[test]fn ack_fault_injection(){let mut s=Simulator::default();s.execute(Action::Start).unwrap();let r=s.execute(Action::Request{command:6}).unwrap();s.execute(Action::InjectAckFailure{count:2}).unwrap();for _ in 0..2{assert!(s.execute(Action::Ack{command:6,request_id:r.request_id}).is_err());}assert_eq!(s.execute(Action::Ack{command:6,request_id:r.request_id}).unwrap().pc_ack,6);}
 #[test]fn independent_press_feedback_holds_on_fault_and_disconnect(){
  let mut s=Simulator::default();s.execute(Action::Start).unwrap();
  let r=s.execute(Action::Request{command:2}).unwrap();s.execute(Action::Ack{command:2,request_id:r.request_id}).unwrap();
  let a=s.execute(Action::Poll{dt_ms:50}).unwrap();
  assert!(a.lh_servo_position>a.rh_servo_position && a.rh_servo_position>0.);
  s.execute(Action::Fault{index:0,id:205}).unwrap();
  let b=s.execute(Action::Poll{dt_ms:50}).unwrap();assert_eq!(b.lh_servo_position,a.lh_servo_position);assert_eq!(b.rh_servo_velocity,0.);
  s.execute(Action::ClearFault{index:0}).unwrap();s.execute(Action::Connect{enabled:false}).unwrap();
  let c=s.execute(Action::Poll{dt_ms:50}).unwrap();assert_eq!(c.rh_servo_position,a.rh_servo_position);
 }
 #[test]fn block_arrays_cover_last_fault_and_position(){
  let mut s=Simulator::default();let r=s.execute(Action::Fault{index:49,id:205}).unwrap();
  assert_eq!(r.telegram_words.len(),200);assert_eq!(r.fault_words.len(),50);
  assert_eq!(r.fault_words[0],65535);assert_eq!(r.fault_words[49],205);
  assert!(s.execute(Action::Fault{index:50,id:205}).is_err());
 }
 #[test]fn disconnect(){let mut s=Simulator::default();s.execute(Action::Connect{enabled:false}).unwrap();assert!(s.execute(Action::Start).is_err());assert!(!s.execute(Action::Poll{dt_ms:50}).unwrap().connected);}
}
