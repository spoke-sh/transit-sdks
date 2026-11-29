use std::{env, fs};
use transit_client::{ClientConfig, Credential};
use transit_station_sdk::{
    behavior::{Binding, FailurePolicy, Step},
    capture::{CaptureError, Declaration, Request},
    catalog::Client,
};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let [phase, url, base]: [String; 3] =
        env::args().skip(1).collect::<Vec<_>>().try_into().unwrap();
    let binding = Binding::restore(&fs::read_to_string(format!("{base}.binding"))?)?;
    let connection = binding.connection().clone();
    let credential = Credential::new(
        connection.scope().resource().realm(),
        binding.principal,
        format!("{base}.seed"),
    )?;
    let mut client = Client::open(
        ClientConfig::growing(&url)?.with_timeout(30000)?,
        credential,
        connection,
        None,
    )?;
    let mut originals = Vec::new();
    for kind in ["http", "grpc"] {
        let path = |field: &str| format!("{base}.{kind}.{field}");
        let target = Declaration::restore(&fs::read_to_string(path("capture"))?)?;
        if phase == "refuse" {
            client.create_capture(&target)?;
            assert!(client.preparation_failure(&target)?.is_none());
            let req = Request::new(
                target.clone(),
                &fs::read_to_string(path("route"))?,
                None,
                &fs::read(path("metadata"))?,
                &fs::read(path("data"))?,
            )?;
            for _ in 0..2 {
                match client.prepare_capture_member(&req, 0) {
                    Err(CaptureError::PreparationRefused(f)) => {
                        assert!(Some(f) == client.preparation_failure(&target)?)
                    }
                    v => panic!("expected original refusal: {v:?}"),
                }
            }
        }
        let witness = client.preparation_failure(&target)?.unwrap();
        assert_eq!(
            witness.diagnostic["cause"],
            if kind == "http" {
                "InvalidHttpRequest"
            } else {
                "InvalidGrpcBatch"
            }
        );
        originals.push((target, witness));
    }
    if phase == "complete" {
        let mut session = client.bind_behavior(binding)?;
        let mut result = Step::Recovering;
        for _ in 0..16 {
            if result != Step::Recovering {
                break;
            }
            result = session.step(FailurePolicy::Stop, |turn| {
                for (target, witness) in &originals {
                    assert!(&turn.complete_preparation(target)? == witness);
                }
                turn.put(b"handled", b"not_dispatched")
            })?;
        }
        assert_eq!(result, Step::Committed);
    }
    Ok(())
}
