package main
import (
 "log"
 "os"
 "telesrv/internal/store/postgres"
)
func main(){
 const fixture="postgresql://fixture:fixture-only@127.0.0.1:5432/flygram_fence_qa?sslmode=disable"
 if os.Getenv("FLYGRAM_QA_PG_DSN")!=fixture {log.Fatal("refusing nonfixture database")}
 status,err:=postgres.MigrateAndStatus(fixture)
 if err!=nil || status.Dirty || status.Empty {log.Fatalf("fixture native migration failed: %v",err)}
}
