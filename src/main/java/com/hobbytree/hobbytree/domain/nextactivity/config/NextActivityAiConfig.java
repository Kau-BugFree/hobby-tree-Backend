package com.hobbytree.hobbytree.domain.nextactivity.config;

import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Configuration;

@Configuration(proxyBeanMethods = false)
@EnableConfigurationProperties(NextActivityAiProperties.class)
public class NextActivityAiConfig {}
