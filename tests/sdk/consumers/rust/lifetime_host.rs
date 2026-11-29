#[path = "rust_native_lifetime.rs"]
mod native_lifetime;
use std::{env, fs};
use transit_client::{ClientConfig, Credential, ErrorKind};
use transit_sdk_examples::codecs::U64Codec;
use transit_station_sdk::{
    Codec,
    behavior::{BehaviorError, Binding, FailurePolicy, Step},
    catalog::Client,
};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let [url, seed, path]: [String; 3] =
        env::args().skip(1).collect::<Vec<_>>().try_into().unwrap();
    let binding = Binding::restore(&fs::read_to_string(path)?)?;
    let connection = binding.connection().clone();
    let principal = binding.principal;
    let open = || {
        let credential = Credential::new(
            connection.scope().resource().realm(),
            principal,
            seed.clone(),
        )?;
        Client::open(
            ClientConfig::growing(&url)?.with_timeout(10000)?,
            credential,
            connection.clone(),
            None,
        )
    };
    let mut client = open()?;
    let images = native_lifetime::mappings();
    {
        let mut session = client.bind_behavior(binding.clone())?;
        let mut callbacks = 0;
        let mut failed_claim = None;
        for _ in 0..16 {
            let result = session.step(FailurePolicy::BlockInput, |turn| {
                callbacks += 1;
                assert_eq!(turn.kind(), "cast");
                // Stage a real write before application decoding fails. Recovery must discard it.
                turn.put(b"value", b"uncommitted")?;
                let error = U64Codec
                    .decode(turn.body())
                    .expect_err("malformed input decoded");
                assert_eq!(error.kind, ErrorKind::Codec);
                assert_eq!(error.phase, "example-format");
                failed_claim = Some(turn.claim_turn());
                Err(error)
            });
            match result {
                Ok(Step::Recovering) => continue,
                Err(BehaviorError::Definite(error)) => {
                    assert_eq!(error.kind, ErrorKind::Codec);
                    assert_eq!(error.phase, "example-format");
                    break;
                }
                Err(BehaviorError::Uncertain {
                    binding: original,
                    claim_turn,
                    cause,
                }) => {
                    assert_eq!(cause.kind, ErrorKind::UnknownOutcome);
                    assert_eq!(original.save(), binding.save());
                    assert!(failed_claim.is_some() && claim_turn == failed_claim);
                    // Only the independently reopened durable blocked input below
                    // can establish that the failure decision actually landed.
                    break;
                }
                other => panic!("unexpected decode outcome: {other:?}"),
            }
        }
        assert_eq!(callbacks, 1);
        assert!(failed_claim.is_some());
    }
    // Destroy the native client, then recover through an independent binding.
    client.close()?;
    native_lifetime::retained(&images);
    let mut client = open()?;
    let mut reopened = client.bind_behavior(binding)?;
    let progress = reopened.progress()?;
    assert!(progress.blocked && progress.completed == 0);
    client.close()?;
    native_lifetime::retained(&images);
    Ok(())
}
