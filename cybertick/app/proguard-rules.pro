# Crash and OTA reports carry stack frames: keep file names and line numbers so they can be decoded with the archived mapping.txt
# (release-mappings/<versionCode>/, see app/build.gradle.kts). The libraries bring their own keep rules.
-keepattributes SourceFile,LineNumberTable
